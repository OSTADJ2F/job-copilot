import type { DescribeReply, ScanReply, ScanScope } from "../shared/types";
import { autofillStep } from "./detect";
import { DOC } from "./fill";
import { formFreeText, headingsOf, jsonLd } from "./pagetext";
import { deepActive, hasPassword, snapshotFields, type SnapshotOpts } from "./snapshot";

/** Reads the form on command: all fields, the fresh ones, one by ID, or the one holding the focus. Only a probing scan
 *  (the user clicked Scan) opens dropdowns to read their options. */
export async function scanCommand(doc: Document, frame: number, scope: ScanScope, probe: boolean): Promise<ScanReply> {
  let only: SnapshotOpts["only"];
  if (scope === "all") only = undefined;
  else if (scope === "fresh") only = "fresh";
  else if ("id" in scope) only = { id: scope.id };
  else {
    const el = deepActive(doc);
    only = el ? { el } : undefined;
    if (!el) return { doc: DOC, frame, url: doc.location.href, fields: [], has_password: hasPassword(doc) };
  }
  const fields = await snapshotFields(doc, frame, { probe, only });
  const reply: ScanReply = { doc: DOC, frame, url: doc.location.href, fields, has_password: hasPassword(doc) };
  if (autofillStep(doc)) reply.autofill = true;
  return reply;
}

/** The page as linking needs it, reading no field. */
export function describeCommand(doc: Document): DescribeReply {
  const reply: DescribeReply = { doc: DOC, url: doc.location.href, title: doc.title, headings: headingsOf(doc),
    text: formFreeText(doc), jsonld: jsonLd(doc), has_password: hasPassword(doc) };
  if (autofillStep(doc)) reply.autofill = true;
  return reply;
}
