import type { CapturedField, Field, FieldKind, StepMessage, SubmitMessage } from "../shared/types";
import { isApplicationForm } from "./detect";
import { DOC, userEdited, valuesSet } from "./fill";
import { norm } from "./labels";
import { visibleMainText } from "./pagetext";
import { deepAll, describedField, hasPassword, heldFields, readValue, snapshotNow } from "./snapshot";
import { CONSENT, CONSENT_QUESTION, groupMembers } from "./widgets";

/*
 * Submit capture (spec §6.6). When the user clicks a submit-type button (or a form submits), every filled value of
 * this document is read and handed to `cb`: with each field's label, kind, the plan source the extension filled it
 * from, whether the user edited it (on the page, or in the panel before the extension wrote it), and its options. It listens in the capture phase and never prevents or
 * stops anything: the user's click goes through. Only trusted events count. A click and the submit event it causes
 * count once. "Next" and "Continue" are not submits. Only a submit of a form that holds tagged fields counts (or, for
 * a button outside any form, a document that holds some): the "Apply now" of a posting and a footer's subscribe form
 * are none of ours. A button that says submit in a document that held tagged fields, none of them left (a read-only
 * review step), counts too, with nothing captured (`held`). Never captured: file contents (the name only), consent (a
 * checkbox or a question that says so, as the fill plan's rule has it, or a choice whose value does), passwords
 * (never tagged).
 * A click on Next, Continue, Review or Save and continue (a step of a multi-step form) hands `onStep` what the step
 * holds, by the same rules: it only reads, and it is never a submit.
 * With `frame` (this frame's ID, once known), a submit click first reads the whole form passively (nothing is
 * opened; every field is tagged) when the page is an application form and no sign-in, and sends those fields as
 * `scanned`: an application filled by hand, never scanned, is recorded too.
 * armChange then watches the page for what a confirmation looks like when the site does not navigate: most of its
 * text replaced, or a dialog opening.
 */

const SUBMIT_TEXT = /\b(submit( application)?|send application|apply now|finish( application)?|complete application)\b/i;
const NOT_SUBMIT_TEXT = /^\s*(next|continue)\b/i;
const STEP_TEXT = /^\s*(next|continue|review)\b|\bsave\s*(and|&)\s*continue\b/i;
const NATIVE = "button[type=submit], input[type=submit], input[type=image], button:not([type])";
const DIALOG = "[role=dialog], [role=alertdialog], dialog[open], [aria-modal=true]";
const ONCE_MS = 1000;    // a click and the submit event it causes
const CHANGE_MS = 30000; // how long after a submit a change counts as its outcome
const QUIET_MS = 400;
const CHANGED = 0.3;

const CHOICES = new Set<FieldKind>(["select", "radio", "checkbox_group", "combobox"]);

/** Consent by the same rule as the helper's (fill_plan.py): the broad words only make a checkbox consent, a question
 *  that asks for it is consent in any kind, and so is a choice whose value says so. */
export function isConsent(kind: FieldKind, label: string, value: unknown): boolean {
  if ((kind === "checkbox" && CONSENT.test(label)) || CONSENT_QUESTION.test(label)) return true;
  return CHOICES.has(kind) && (Array.isArray(value) ? value : [value]).some((v) => typeof v === "string" && CONSENT.test(v));
}

/** The submit's form (or the document, for a button outside any) holds fields the extension tagged. */
const holdsFields = (from: Element | null, doc: Document): boolean => {
  const root = from?.closest("form") ?? doc;
  return !!root.querySelector("[data-jc-id]") || deepAll(root, "[data-jc-id]").length > 0;
};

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

/** The button a click lands on, when it moves a multi-step form on (Next, Continue, Review, Save and continue). */
export function stepButton(path: EventTarget[]): HTMLElement | null {
  for (const el of path) {
    if (!(el instanceof HTMLElement) || !el.matches(`${NATIVE}, button, [role=button], input[type=button]`)) continue;
    if ((el as HTMLButtonElement).disabled || el.getAttribute("aria-disabled") === "true") return null;
    return STEP_TEXT.test(labelOf(el)) ? el : null;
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
    if (!f || id in values) continue;
    const members = f.kind === "radio" || f.kind === "checkbox_group" ? groupMembers(el, id) : undefined;
    const value = readValue(f.kind, el, members);
    if (isConsent(f.kind, f.label, value)) continue;
    values[id] = value;
    const mine = set.get(id);
    const editedInPanel = !!mine?.edited && mine.doc === DOC;   // the user's own value, written by the extension
    fields[id] = { label: f.label, kind: f.kind, user_edited: userEdited(id) || editedInPanel,
      ...(mine?.source && mine.doc === DOC ? { source: mine.source } : {}), ...(f.options?.length ? { options: f.options } : {}) };
  }
  return { doc: DOC, url: doc.location.href, values, fields };
}

/** Calls `cb` with what the frame holds each time the user submits, and `onStep` each time the user moves a multi-step
 *  form on (see above). Returns stop. */
export function watchSubmit(cb: (m: Omit<SubmitMessage, "kind">) => void, doc: Document = document,
  onStep?: (m: Omit<StepMessage, "kind">) => void, frame?: () => number | undefined): () => void {
  let last = -Infinity;
  let scanned: Field[] | undefined;
  /** The passive scan, once per submit (a click and the submit event it causes). */
  const scan = (): void => {
    if (Date.now() - last < ONCE_MS) return;
    const n = frame?.();
    scanned = n !== undefined && isApplicationForm(doc, doc.location.href) && !hasPassword(doc) ? snapshotNow(doc, n) : undefined;
  };
  /** `held`: the document held tagged fields, perhaps none left: a submit with nothing captured counts. */
  const fire = (held = false): void => {
    const now = Date.now();
    if (now - last < ONCE_MS) return;
    const m = capture(doc);
    const empty = !Object.keys(m.fields).length;
    if (empty && !held) return;
    last = now;
    const out = empty ? { ...m, held: true } : m;
    cb(scanned?.length ? { ...out, scanned } : out);
  };
  // a review step: a button that says submit, in a document that held tagged fields and shows none now (a submit button
  // of another form while ours still shows, a newsletter box's, is none of ours)
  const says = (el: HTMLElement | null | undefined): boolean => !!el && SUBMIT_TEXT.test(labelOf(el)) && heldFields()
    && !holdsFields(null, doc);
  const onClick = (e: Event): void => {
    if (!e.isTrusted) return;
    const path = e.composedPath();
    const button = submitButton(path);
    if (button) {
      scan();
      if (holdsFields(button, doc)) fire();
      else if (says(button)) fire(true);
      return;
    }
    const step = onStep ? stepButton(path) : null;
    if (!step || !holdsFields(step, doc)) return;
    const m = capture(doc);
    if (Object.keys(m.fields).length) onStep!(m);
  };
  const onSubmit = (e: Event): void => {
    // The browser itself fires a form's submit event, trusted, even when a script clicked the button: only the user's
    // own gesture (transient user activation) counts.
    if (!e.isTrusted || navigator.userActivation?.isActive === false) return;
    const by =(e as SubmitEvent).submitter;
    if (by && NOT_SUBMIT_TEXT.test(labelOf(by))) return;
    scan();
    if (holdsFields(e.target instanceof Element ? e.target : null, doc)) fire();
    else if (says(by)) fire(true);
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

/** After a submit: calls `report` with the page's text (20000 characters) each time its visible text has changed by
 *  more than 30% (from the text last reported) or a dialog appeared, for 30 s: a "Submitting..." page may come first
 *  and the confirmation after it. Arming again replaces the watch. Returns stop. */
export function armChange(report: (text: string) => void, doc: Document = document, windowMs = CHANGE_MS): () => void {
  disarm?.();
  let before = visibleMainText(doc, 20000), dialogsBefore = dialogs(doc);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const obs = new MutationObserver(() => {
    clearTimeout(timer);
    timer = setTimeout(check, QUIET_MS);
  });
  const stop = (): void => { obs.disconnect(); clearTimeout(timer); clearTimeout(expiry); if (disarm === stop) disarm = undefined; };
  const check = (): void => {
    const text = visibleMainText(doc, 20000);
    const open = dialogs(doc);
    const changed = changeRatio(before, text) > CHANGED || open > dialogsBefore;
    dialogsBefore = open;
    if (changed) { before = text; report(text); }
  };
  const expiry = setTimeout(stop, windowMs);
  obs.observe(doc, { childList: true, subtree: true, characterData: true, attributes: true,
    attributeFilter: ["open", "hidden", "aria-hidden", "style", "class"] });
  disarm = stop;
  return stop;
}
