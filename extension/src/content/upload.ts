import type { AttachCommand, AttachReply, FilePart, FileReply, FileRequest, FillResult, FrameCommand } from "../shared/types";
import { userEdited } from "./edits";
import { DOC, fillField, valuesSet } from "./fill";
import { outline } from "./mark";
import { settled, type SettleOptions } from "./session";
import { describedField, snapshotFields } from "./snapshot";
import { checkValue } from "./verify";
import { fieldElement } from "./widgets";

/*
 * The résumé upload, in one frame. attachFile puts a file in a form's file input the way a user's pick does: the
 * input's file list from a DataTransfer, then input and change events (bubbling), and the name read back. The input
 * is never clicked, so no file dialog opens. Many sites (Greenhouse, Lever, Ashby, Workday) read an uploaded résumé
 * and fill fields from it: after the page settles, restoreFilled puts back each value this frame's plans set that
 * the page now shows differently, unless the user edited that field. Fields this frame never set keep whatever the
 * site put there. The file comes from the helper through the background, in base64 parts (fetchFile).
 */

const COVER = /cover\s*letter/i;
const WORD = new Set([".doc", ".docx", "application/msword",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document"]);
const MAX_PARTS = 50;   // 35 MB of base64: far more than any résumé

/** The format to upload into a field with this `accept`: a Word file when it takes .doc or .docx and not .pdf,
 *  else a PDF. */
export function formatFor(accept: string | null | undefined): "pdf" | "docx" {
  const types = (accept ?? "").split(",").map((t) => t.trim().toLowerCase()).filter(Boolean);
  const pdf = types.some((t) => t === ".pdf" || t === "application/pdf");
  return types.some((t) => WORD.has(t)) && !pdf ? "docx" : "pdf";
}

/** Asks for every part of a file, one after another, and joins them. Throws when a part is refused or does not
 *  belong with the first. */
export async function fetchFile(get: (part: number) => Promise<FileReply | null | undefined>):
  Promise<{ name: string; mime: string; b64: string }> {
  const chunks: string[] = [];
  let first: FilePart | undefined;
  for (let part = 0; part < (first?.parts ?? 1); part++) {
    const r = await get(part);
    if (!r?.ok) throw new Error(r?.error ?? "no reply from the helper");
    if (!first && !(r.parts >= 1 && r.parts <= MAX_PARTS)) throw new Error(`a file in ${r.parts} parts`);
    first ??= r;
    if (r.part !== part || r.name !== first.name || r.parts !== first.parts) throw new Error("the file changed while it was sent");
    chunks.push(r.b64);
  }
  return { name: first!.name, mime: first!.mime, b64: chunks.join("") };
}

/** Puts one file (`b64`: its bytes) in file input `fieldId` and reads its name back. */
export async function attachFile(fieldId: string, name: string, mime: string, b64: string): Promise<FillResult> {
  const id = fieldId;
  const el = fieldElement(id);
  if (!el) return { id, ok: false, error: "not found" };
  if (!(el instanceof HTMLInputElement) || el.type !== "file") return { id, ok: false, error: "not a file field" };
  try {
    const raw = atob(b64);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    const list = new DataTransfer();
    list.items.add(new File([bytes], name, { type: mime }));
    el.files = list.files;
    for (const type of ["input", "change"]) el.dispatchEvent(new Event(type, { bubbles: true, composed: true }));
  } catch (e) {
    return { id, ok: false, error: String(e) };
  }
  const got = el.files?.[0]?.name ?? "";
  return got === name ? { id, ok: true, got } : { id, ok: false, got, error: "the file did not stick" };
}

export type Restored = AttachReply["restored"][number];

/** Each value this frame's plans set in this document that the page now shows differently (read the way a fill
 *  reads it back), set again: outlined amber once back, red when it would not go back. A field the user edited, or
 *  one this frame never set, is left alone. */
export async function restoreFilled(): Promise<Restored[]> {
  const out: Restored[] = [];
  for (const [id, set] of valuesSet()) {
    const field = describedField(id), el = fieldElement(id);
    if (set.doc !== DOC || !field || !el || userEdited(id) || checkValue(field, el, set.value).ok) continue;
    const r = await fillField(field, set.value);
    outline(field, r.ok ? "amber" : "red");
    out.push(r.ok ? { id, ok: true } : { id, ok: false, error: r.error ?? "value did not stick" });
  }
  return out;
}

type Outcome = Omit<AttachReply, "fields">;

async function attachAndSettle(id: string, file: { name: string; mime: string; b64: string }, opts: SettleOptions,
  restore: boolean): Promise<Outcome> {
  const r = await attachFile(id, file.name, file.mime, file.b64);
  const field = describedField(id);
  if (field) outline(field, r.ok ? "green" : "red");
  if (!r.ok) return { ok: false, error: r.error, restored: [] };
  await settled(document, opts);
  return { ok: true, name: file.name, restored: restore ? await restoreFilled() : [] };
}

/** Attaches the résumé, waits for the page to settle (a résumé parser runs), then puts back what it overwrote. */
export function attachResumeAndRestore(fieldId: string, name: string, mime: string, b64: string,
  opts: SettleOptions = {}): Promise<Outcome> {
  return attachAndSettle(fieldId, { name, mime, b64 }, opts, true);
}

/** The background's attach command: refused for another document, a cover letter field, or (unless `force`) a
 *  field where the user picked a file; else the résumé's parts are fetched through `get`, in the format the
 *  field accepts, attached, and with `restore` the parser's overwrites are put back. `frame`: for the snapshot. */
export async function attachCommand(cmd: AttachCommand, get: (req: FileRequest) => Promise<FileReply | null | undefined>,
  frame: number, opts: SettleOptions = {}): Promise<AttachReply> {
  const no = (error: string): AttachReply => ({ ok: false, error, restored: [] });
  if (cmd.doc !== DOC) return no("the page changed");
  const field = describedField(cmd.id), el = fieldElement(cmd.id);
  if (!field || !el) return no("not found");
  if (COVER.test(field.label)) return no("a cover letter field");
  if (!cmd.force && userEdited(cmd.id)) return no("you chose your own file");
  const format = formatFor(el.getAttribute("accept"));
  let file;
  try {
    file = await fetchFile((part) => get({ kind: "file", job_id: cmd.job_id, which: "resume", part, format, original: cmd.original }));
  } catch (e) {
    return no(e instanceof Error ? e.message : String(e));
  }
  const done = await attachAndSettle(cmd.id, file, opts, cmd.restore);
  return done.ok && cmd.snapshot ? { ...done, fields: await snapshotFields(document, frame) } : done;
}

/** The background's outline command (the résumé field waits for its file): false for another document. */
export function outlineCommand(cmd: Extract<FrameCommand, { kind: "outline" }>): boolean {
  const field = cmd.doc === DOC ? describedField(cmd.id) : undefined;
  if (!field || !fieldElement(cmd.id)) return false;
  outline(field, cmd.color);
  return true;
}
