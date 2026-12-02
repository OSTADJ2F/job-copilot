import type { CapturedField, SubmitMessage } from "../shared/types";
import { DOC, userEdited, valuesSet } from "./fill";
import { norm } from "./labels";
import { visibleMainText } from "./pagetext";
import { deepAll, describedField, readValue } from "./snapshot";
import { CONSENT, CONSENT_QUESTION, groupMembers } from "./widgets";

/*
 * Submit capture (spec §6.6). When the user clicks a submit-type button (or a form submits), every filled value of
 * this document is read and handed to `cb`: with each field's label, kind, the plan source the extension filled it
 * from, whether the user edited it, and its options. It listens in the capture phase and never prevents or
 * stops anything: the user's click goes through. Only trusted events count. A click and the submit event it causes
 * count once. "Next" and "Continue" are not submits. Never captured: file contents (the name only), consent
 * fields (the user's alone), passwords (never tagged).
 * armChange then watches the page for what a confirmation looks like when the site does not navigate: most of its
 * text replaced, or a dialog opening.
 */

const SUBMIT_TEXT = /\b(submit( application)?|send application|apply now|finish( application)?|complete application)\b/i;
const NOT_SUBMIT_TEXT = /^\s*(next|continue)\b/i;
const NATIVE = "button[type=submit], input[type=submit], input[type=image], button:not([type])";
const DIALOG = "[role=dialog], [role=alertdialog], dialog[open], [aria-modal=true]";
const ONCE_MS = 1000;    // a click and the submit event it causes
const CHANGE_MS = 30000; // how long after a submit a change counts as its outcome
const QUIET_MS = 400;
const CHANGED = 0.3;

const labelOf = (el: HTMLElement): string =>
  norm(el instanceof HTMLInputElement ? el.value : el.innerText || el.textContent);

/** The button a click lands on, when it submits: a native submit control, a button with no type inside a form, or a
 *  button (or role=button) that says so. */
export function submitButton(path: EventTarget[]): HTMLElement | null {
  for (const el of path) {
    if (!(el instanceof HTMLElement)) continue;
    const button = el.matches(`${NATIVE}, button, [role=button]`);
    if (!button) continue;
    if ((el as HTMLButtonElement).disabled || el.getAttribute("aria-disabled") === "true") return null;
    const text = labelOf(el);
    if (NOT_SUBMIT_TEXT.test(text)) return null;
    if (el.matches(NATIVE) && (el.matches("button:not([type])") ? el.closest("form") : true)) return el;
    if (el.matches("button, [role=button]") && SUBMIT_TEXT.test(text)) return el;
    return null;   // some other button: the user's own business
  }
  return null;
}

/** Every tagged field of this document as the snapshot reads it now. */
export function capture(doc: Document = document): Omit<SubmitMessage, "kind"> {
  const set = valuesSet();
  const values: Record<string, unknown> = {};
  const fields: Record<string, CapturedField> = {};
  for (const el of deepAll(doc, "[data-jc-id]")) {
    const id = el.getAttribute("data-jc-id")!;
    const f = describedField(id);
    if (!f || id in values || CONSENT.test(f.label) || CONSENT_QUESTION.test(f.label)) continue;
    const members = f.kind === "radio" || f.kind === "checkbox_group" ? groupMembers(el, id) : undefined;
    values[id] = readValue(f.kind, el, members);
    const mine = set.get(id);
    fields[id] = { label: f.label, kind: f.kind, user_edited: userEdited(id),
      ...(mine?.source && mine.doc === DOC ? { source: mine.source } : {}), ...(f.options?.length ? { options: f.options } : {}) };
  }
  return { doc: DOC, url: doc.location.href, values, fields };
}

/** Calls `cb` with what the frame holds each time the user submits (see above). Returns stop. */
export function watchSubmit(cb: (m: Omit<SubmitMessage, "kind">) => void, doc: Document = document): () => void {
  let last = -Infinity;
  const fire = (): void => {
    const now = Date.now();
    if (now - last < ONCE_MS) return;
    last = now;
    cb(capture(doc));
  };
  const onClick = (e: Event): void => { if (e.isTrusted && submitButton(e.composedPath())) fire(); };
  const onSubmit = (e: Event): void => {
    // The browser itself fires a form's submit event, trusted, even when a script clicked the button: only the user's
    // own gesture (transient user activation) counts.
    if (!e.isTrusted || navigator.userActivation?.isActive === false) return;
    const by =(e as SubmitEvent).submitter;
    if (by && NOT_SUBMIT_TEXT.test(labelOf(by))) return;
    fire();
  };
  doc.addEventListener("click", onClick, true);
  doc.addEventListener("submit", onSubmit, true);
  return () => { doc.removeEventListener("click", onClick, true); doc.removeEventListener("submit", onSubmit, true); };
}

const lines = (text: string): Set<string> => new Set(text.split("\n").map(norm).filter(Boolean));
const dialogs = (doc: Document): number => deepAll(doc, DIALOG).filter((d) => d.checkVisibility()).length;

/** How much of the text differs: lines on one side only, over all lines. */
export function changeRatio(before: string, after: string): number {
  const a = lines(before), b = lines(after);
  const all = new Set([...a, ...b]);
  if (!all.size) return 0;
  let both = 0;
  for (const l of a) if (b.has(l)) both++;
  return 1 - both / all.size;
}

let disarm: (() => void) | undefined;

/** After a submit: calls `report` with the page's text (20000 characters) once its visible text changed by more than
 *  30% or a dialog appeared, within 30 s; then stops. Arming again replaces the watch. Returns stop. */
export function armChange(report: (text: string) => void, doc: Document = document, windowMs = CHANGE_MS): () => void {
  disarm?.();
  const before = visibleMainText(doc, 20000), dialogsBefore = dialogs(doc);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const obs = new MutationObserver(() => {
    clearTimeout(timer);
    timer = setTimeout(check, QUIET_MS);
  });
  const stop = (): void => { obs.disconnect(); clearTimeout(timer); clearTimeout(expiry); if (disarm === stop) disarm = undefined; };
  const check = (): void => {
    const text = visibleMainText(doc, 20000);
    if (changeRatio(before, text) > CHANGED || dialogs(doc) > dialogsBefore) { stop(); report(text); }
  };
  const expiry = setTimeout(stop, windowMs);
  obs.observe(doc, { childList: true, subtree: true, characterData: true, attributes: true,
    attributeFilter: ["open", "hidden", "aria-hidden", "style", "class"] });
  disarm = stop;
  return stop;
}
