import type { Field, FillResult, FixAction, FixRequest, ItemResult, PlanItem, Source } from "../shared/types";
import { ROUND_MS, runActions } from "./actions";
import { currentValue, eventTarget, markTicked, notAnEdit, onlyFocus, ownerOf, recordSet, tickedByUs, userOwns } from "./ownership";
import { norm, optionLabel } from "./labels";
import { outline, type OutlineColor } from "./mark";
import { scopeOf } from "./scope";
import { afterFrames, comboValue, deepActive, describedField, sameField } from "./snapshot";
import { checkValue, list, refusal, text, truthy, type Value } from "./verify";
import {
  CONSENT, choices, fieldElement, fold, groupMembers, inOurClick, matchText, setChecked, setCombo, setEditable, setSelect, setText,
} from "./widgets";

export { ownerOf, tickedByUs, trackUserEdits, userEdited, valuesSet } from "./ownership";

/*
 * fillField writes one planned value into its field, waits for the page to settle, and reads the value
 * back: `ok` is true only when the page shows exactly the target (case and spacing aside). Never touched
 * (error "refused"): password inputs, submit-type and submit/next/continue/apply/send buttons, and a
 * consent-labelled choice of any kind: checkbox, group option, radio, select or combobox option (in a
 * checkbox group the other options are still set). An empty value ("", or [] for a single-value field)
 * touches nothing.
 * applyItems carries out a fill plan's items in one frame: never over a user's edit (edits.ts), never
 * re-typing a value that is already there, with field fix for what did not stick.
 */

const TEXT_KINDS = new Set(["text", "textarea", "email", "tel", "number", "date"]);
let queue: Promise<unknown> = Promise.resolve();

const refused = (id: string): FillResult => ({ id, ok: false, error: "refused" });
const readBack = (id: string, got: unknown, ok: boolean): FillResult =>
  ok ? { id, ok, got } : { id, ok, got, error: "value did not stick" };

/** Fills one field and reads it back. Calls run one at a time, so two comboboxes never fight over focus. */
export function fillField(field: Field, value: Value): Promise<FillResult> {
  const run = queue.then(() => fillOne(field, value));
  queue = run.catch(() => undefined);   // one failing fill never blocks the next
  return run;
}

async function fillOne(field: Field, value: Value): Promise<FillResult> {
  const { id } = field;
  try {
    const el = fieldElement(id);
    if (!el) return { id, ok: false, error: "not found" };
    const no = refusal(field, el, value);
    if (no) return no === "refused" ? refused(id) : { id, ok: false, error: no };
    return await byKind(field, el, value);
  } catch (e) {
    return { id, ok: false, error: String(e) };
  }
}

async function byKind(field: Field, el: HTMLElement, value: Value): Promise<FillResult> {
  const { id, kind } = field;
  const settle = (): Promise<void> => afterFrames(el.ownerDocument.defaultView ?? window);
  if (TEXT_KINDS.has(kind) && (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)) {
    setText(el, text(value));
    await settle();
    const r = checkValue(field, el, value);
    return readBack(id, r.got, r.ok);
  }
  if (kind === "select" && el instanceof HTMLSelectElement) {
    const wanted = el.multiple ? list(value) : [text(value)];
    const opts = choices(el);
    const picks = wanted.map((w) => matchText(opts.map((o) => o.text), w));
    if (picks.includes(-1)) return { id, ok: false, got: checkValue(field, el, value).got, error: "no matching option" };
    setSelect(el, picks.map((i) => opts[i]));
    await settle();
    const r = checkValue(field, el, value);
    return readBack(id, r.got, r.ok);
  }
  if (kind === "radio") {
    const members = groupMembers(el, id);
    const i = matchText(members.map(optionLabel), text(value));
    if (i < 0) return { id, ok: false, got: checkValue(field, el, value).got, error: "no matching option" };
    setChecked(members[i], true);
    await settle();
    const r = checkValue(field, el, value);
    return readBack(id, r.got, r.ok);
  }
  if (kind === "checkbox_group") return fillGroup(field, el, list(value), settle);
  if (kind === "checkbox" && el instanceof HTMLInputElement) {
    setChecked(el, truthy(value));
    await settle();
    const r = checkValue(field, el, value);
    return readBack(id, r.got, r.ok);
  }
  if (kind === "combobox") return fillCombo(id, el, text(value), settle);
  if (kind === "contenteditable") {
    setEditable(el, text(value));
    await settle();
    const r = checkValue(field, el, value);
    return readBack(id, r.got, r.ok);
  }
  return { id, ok: false, error: `cannot fill a ${kind} field here` };
}

/** Ticks the wanted options, after checking every one exists (else nothing changes), and unticks only options the
 *  extension ticked itself: a box the user or the site ticked stays ticked. A consent option is the user's alone:
 *  never ticked or unticked, and asking for it is refused. */
async function fillGroup(field: Field, el: HTMLElement, wanted: string[], settle: () => Promise<void>): Promise<FillResult> {
  const { id } = field;
  const members = groupMembers(el, id);
  const labels = members.map(optionLabel);
  const missing = wanted.find((w) => matchText(labels, w) < 0);
  if (missing !== undefined) return { id, ok: false, got: checkValue(field, el, wanted).got, error: `option not found: ${missing}` };
  const asked = new Set(wanted.map((w) => matchText(labels, w)));
  const consent = labels.map((l) => CONSENT.test(l));
  const ours = tickedByUs(id);
  members.forEach((m, j) => {
    if (consent[j]) return;
    if (asked.has(j)) {
      if (!m.checked) markTicked(id, labels[j], true);
      setChecked(m, true);
    } else if (ours.has(labels[j])) {
      setChecked(m, false);
      markTicked(id, labels[j], false);
    }
  });
  await settle();
  // what should show: the wanted options, plus what others ticked and we leave alone
  const expect = [...wanted, ...members.map((m, j) => (m.checked && !asked.has(j) ? labels[j] : null)).filter((x): x is string => x !== null)];
  const r = checkValue(field, el, expect);
  if (consent.some((c, j) => c && asked.has(j))) return { id, ok: false, got: r.got, error: "refused" };
  return readBack(id, r.got, r.ok);
}

/** Picks an option, then reads what the combobox shows. ok only when it shows exactly the value; an
 *  option that merely starts like it is an "inexact pick". A combobox already showing the value is left alone. */
async function fillCombo(id: string, el: HTMLElement, want: string, settle: () => Promise<void>): Promise<FillResult> {
  const same = (s: string): boolean => fold(s) === fold(want);
  if (same(comboValue(el))) return { id, ok: true, got: comboValue(el) };
  const { outcome, picked } = await setCombo(el, want);
  await settle();
  const got = comboValue(el);
  const fail = (error: string): FillResult => ({ id, ok: false, got, error });
  if (outcome === "refused") return fail("refused");
  if (outcome === "ambiguous") return fail("ambiguous option");
  if (outcome === "unpicked") return fail("no matching option");   // whatever text the box holds
  if (outcome === "no popup") return same(got) ? { id, ok: true, got } : fail("no matching option");
  if (same(got) && same(picked)) return { id, ok: true, got };
  return fold(got) === fold(picked) ? fail(`inexact pick: ${got}`) : fail("value did not stick");
}

// ---- field fix

const FIX_ROUNDS = 2;
const YES_NO = /^(yes|no|true|false)$/i;
type Target = FixRequest["target"];
export type Ask = (req: FixRequest) => Promise<FixAction[]>;

/** The words a click may carry for this field (its answer carriers): the target, the field's options, and
 *  both Yes and No for a checkbox (a boolean target) or a target that reads yes or no. */
function answerWords(field: Field, target: Target): string[] {
  const words = [...list(target), ...(field.options ?? [])];
  return field.kind === "checkbox" || list(target).some((w) => YES_NO.test(norm(w))) ? [...words, "Yes", "No"] : words;
}

/**
 * For a field whose value did not stick: asks (`ask`, injected: Claude through the helper) for a list of
 * actions given the widget's HTML, runs them inside its container (see scope.ts and actions.ts for what
 * they can reach) and reads the field back with fillField's own rule. At most two rounds; the field is
 * outlined `onOk` (default amber) when it shows the target, else red. `attempts` seeds what was already
 * tried; skipped actions and the reasons go to the next round. Refused before anything is asked, as in
 * fillField: password inputs, submit buttons, consent choices, an empty value.
 */
export function fixField(field: Field, target: Target, ask: Ask,
  opts: { attempts?: string[]; onOk?: OutlineColor; stopped?: () => boolean } = {}): Promise<FillResult> {
  const run = queue.then(() => fixOne(field, target, ask, opts));
  queue = run.catch(() => undefined);
  return run;
}

async function fixOne(field: Field, target: Target, ask: Ask,
  opts: { attempts?: string[]; onOk?: OutlineColor; stopped?: () => boolean }): Promise<FillResult> {
  const { id } = field;
  const attempts = [...(opts.attempts ?? [])];
  let got: unknown;
  try {
    const el = fieldElement(id);
    if (!el) return { id, ok: false, error: "not found" };
    const no = refusal(field, el, target, true);
    if (no) return no === "refused" ? refused(id) : { id, ok: false, error: no };
    const scope = scopeOf(field, el);
    const members = field.kind === "radio" || field.kind === "checkbox_group" ? groupMembers(el, id) : [];
    for (let round = 1; round <= FIX_ROUNDS; round++) {
      if (opts.stopped?.()) return { id, ok: false, got, error: "stopped" };
      const actions = await ask({ field, html: scope.html, target, attempts: [...attempts] });
      if (!actions.length) { attempts.push(`round ${round}: no actions`); break; }
      if (opts.stopped?.()) return { id, ok: false, got, error: "stopped" };
      const { skipped } = await runActions(scope.lookup, actions, el, ROUND_MS, { answers: answerWords(field, target), members, question: field.label });
      await afterFrames(el.ownerDocument.defaultView ?? window);
      const r = checkValue(field, el, target);
      got = r.got;
      if (r.ok) {
        outline(field, opts.onOk ?? "amber");
        return { id, ok: true, got };
      }
      const why = skipped.map((s) => `${JSON.stringify(s.action)} skipped: ${s.why}`).join("; ");
      attempts.push(`round ${round}: ${JSON.stringify(actions)}${why ? `; ${why}` : ""}; the field shows ${JSON.stringify(got)}`);
    }
  } catch (e) {
    outline(field, "red");
    return { id, ok: false, error: String(e) };
  }
  outline(field, "red");
  return { id, ok: false, got, error: "value did not stick" };
}

// ---- a fill plan's items

const STATED = new Set<Source | undefined>(["profile", "answers", "resume"]);
const NO_FIX = new Set(["refused", "not found", "no value"]);

/** This document's name. Field IDs restart in every document, so a plan names the document it was made for. */
export const DOC = [...crypto.getRandomValues(new Uint32Array(2))].map((n) => n.toString(36).padStart(7, "0")).join("");


/**
 * Carries out a fill plan's items in this frame (`fields`: the snapshot's descriptions; default: the latest
 * snapshot's). A plan made for another document (`doc` given and not DOC) is dropped whole. Without `explicit` (Fill
 * all, Fill selected, automatic fills), a field whose value is the user's is never written, outlined or asked about
 * ({state: "user"}), and one the site prefilled is kept ({state: "site"}) unless its item carries `replaceSite`.
 * With `explicit` (the user clicked that field's own Fill) both are written. A field already showing the value is
 * not written again. Every written field's result carries `before`, what it held just before. Filled fields are
 * outlined green (stated) or amber (inferred, drafted). A fill that did not stick goes to fixField when `ask` is
 * given (at most its two rounds), else it is outlined red, as is every ask_user field. Refused fields are outlined
 * red; leave items are untouched.
 */
export async function applyItems(items: PlanItem[],
  opts: { ask?: Ask; fields?: Field[]; doc?: string; explicit?: boolean; run?: number } = {}): Promise<ItemResult[]> {
  if (opts.doc !== undefined && opts.doc !== DOC) return [];
  const given = new Map((opts.fields ?? []).map((f) => [f.id, f]));
  const stopped = (): boolean => opts.run !== undefined && aborted.has(opts.run);
  const out: ItemResult[] = [];
  for (const item of items) {
    if (stopped()) { out.push({ id: item.id, state: "stopped" }); continue; }
    out.push(await applyOne(item, given.get(item.id) ?? describedField(item.id), opts.ask, !!opts.explicit, stopped));
  }
  return out;
}

const aborted = new Set<number>();
/** Stops run `run`: items not yet started come back {state: "stopped"}; the one in progress finishes (a field fix
 *  stops between its rounds). */
export function abortRun(run: number): void { aborted.add(run); }

const FOCUS_KINDS = new Set(["combobox", "contenteditable"]);
const CONTROL = "input, select, textarea, [contenteditable]:not([contenteditable=false]), [role=combobox], [role=textbox]";
/** The user's focus is in another form control: a fill that needs focus would take it from them. */
function userIsElsewhere(el: HTMLElement): boolean {
  const a = deepActive(el.ownerDocument);
  if (!a || a === el.ownerDocument.body || !a.matches(CONTROL)) return false;
  return !(a === el || el.contains(a) || a.contains(el) || a.closest("[role=combobox]")?.contains(el));
}

async function applyOne(item: PlanItem, field: Field | undefined, ask: Ask | undefined, explicit: boolean,
  stopped: () => boolean): Promise<ItemResult> {
  const { id } = item;
  if (item.action === "leave") return { id, state: "left" };
  if (!field || !fieldElement(id) || !sameField(field, fieldElement(id)!)) return { id, state: "failed", error: "not found" };
  const owner = ownerOf(field);
  if (!explicit && owner === "user") return { id, state: "user" };
  if (item.action === "ask_user") {
    outline(field, "red");
    return { id, state: "ask" };
  }
  const value = item.value, color: OutlineColor = STATED.has(item.source) ? "green" : "amber";
  const el = fieldElement(id)!;
  const before = currentValue(field, el);
  const remember = (): void => { recordSet(id, value!, DOC, item.source, item.edited); };
  if (!refusal(field, el, value) && checkValue(field, el, value).ok) {
    outline(field, color);
    remember();
    return { id, state: "same", before };
  }
  if (!explicit && owner === "site" && !item.replaceSite) return { id, state: "site" };
  if (FOCUS_KINDS.has(field.kind) && userIsElsewhere(el)) return { id, state: "stopped" };   // tried again on resume
  const r = await fillField(field, value);
  if (r.ok) {
    outline(field, color);
    remember();
    return { id, state: "filled", before };
  }
  if (r.error === "no value") return { id, state: "left" };
  if (ask && !NO_FIX.has(r.error ?? "") && (explicit || !userOwns(field))) {
    const shown = r.got === undefined ? "" : `; the field shows ${JSON.stringify(r.got)}`;
    const fixed = await fixField(field, value!, ask, { onOk: color, attempts: [`fill: ${r.error}${shown}`], stopped });
    if (fixed.ok) remember();
    return fixed.ok ? { id, state: "filled", before } : { id, state: "failed", error: fixed.error ?? "value did not stick", before };
  }
  if (r.error !== "not found") outline(field, "red");
  return { id, state: "failed", error: r.error ?? "value did not stick", before };
}

/** Reports the user's trusted keydown or pointerdown in a form control or a tagged field (with its ID when it has
 *  one): pause-when-typing and ownership. Never our own clicks; Tab, modifier keys and Escape are moving around.
 *  Returns stop. */
export function watchActivity(doc: Document, report: (id?: string, focus?: boolean) => void): () => void {
  const on = (e: Event): void => {
    if (!e.isTrusted || inOurClick() || notAnEdit(e)) return;
    const { id, el } = eventTarget(e);
    const focus = onlyFocus(e);   // a click into a text field: a fill pauses, the field stays the extension's
    if (id) report(id, focus);
    else if (el) report(undefined, focus);
  };
  doc.addEventListener("keydown", on, true);
  doc.addEventListener("pointerdown", on, true);
  return () => { doc.removeEventListener("keydown", on, true); doc.removeEventListener("pointerdown", on, true); };
}
