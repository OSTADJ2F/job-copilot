import type { Field, FillResult, PlanItem } from "../shared/types";
import { clean, norm, optionLabel, singleLabel } from "./labels";
import { afterFrames, comboValue, deepAll, listboxOf } from "./snapshot";
import {
  fieldElement, fold, forbidden, groupMembers, matchText, readSelect, setChecked, setCombo, setEditable, setSelect, setText,
} from "./widgets";

/*
 * fillField writes one planned value into its field, waits for the page to settle, and reads the value
 * back: `ok` is true only when the page shows the target. Never touched (error "refused"): password
 * inputs, submit-type and submit/next/continue/apply/send buttons, a consent checkbox, and a consent
 * option of a checkbox group (the group's other options are still set).
 * trackUserEdits records the fields the user typed into or clicked, so a refill can leave them alone.
 */

type Value = PlanItem["value"];

const CONSENT = /agree|consent|terms|privacy|acknowledge|certify/i;
const TEXT_KINDS = new Set(["text", "textarea", "email", "tel", "number", "date"]);
const edited = new Set<string>();
const busy = new Set<string>();   // being filled now: Chrome marks the input/change events of our own clicks trusted
let queue: Promise<unknown> = Promise.resolve();
let tracking = false;

const text = (v: Value): string => (Array.isArray(v) ? v.join(", ") : String(v));
const list = (v: Value): string[] => (Array.isArray(v) ? v : [String(v)]);
const truthy = (v: Value): boolean => v === true || /^(true|yes|on|checked)$/i.test(String(v));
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
  busy.add(id);
  try {
    const el = fieldElement(id);
    if (!el) return { id, ok: false, error: "not found" };
    if ((el instanceof HTMLInputElement && el.type === "password") || forbidden(el)) return refused(id);
    if (value === undefined || value === null) return { id, ok: false, error: "no value" };
    return await byKind(field, el, value);
  } catch (e) {
    return { id, ok: false, error: String(e) };
  } finally {
    busy.delete(id);
  }
}

async function byKind(field: Field, el: HTMLElement, value: Value): Promise<FillResult> {
  const { id, kind } = field;
  const settle = (): Promise<void> => afterFrames(el.ownerDocument.defaultView ?? window);
  if (TEXT_KINDS.has(kind) && (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)) {
    setText(el, text(value));
    await settle();
    return readBack(id, el.value, el.value === text(value));
  }
  if (kind === "select" && el instanceof HTMLSelectElement) {
    const wanted = el.multiple ? list(value) : [text(value)];
    const read = (): string | string[] => (el.multiple ? readSelect(el) : readSelect(el)[0] ?? "");
    if (!setSelect(el, wanted)) return { id, ok: false, got: read(), error: "no matching option" };
    await settle();
    const got = readSelect(el);
    return readBack(id, read(), got.length === wanted.length && wanted.every((w) => got.some((g) => fold(g) === fold(w))));
  }
  if (kind === "radio") {
    const members = groupMembers(el, id);
    const labels = members.map(optionLabel);
    const read = (): string | null => labels[members.findIndex((m) => m.checked)] ?? null;
    const i = matchText(labels, text(value));
    if (i < 0) return { id, ok: false, got: read(), error: "no matching option" };
    setChecked(members[i], true);
    await settle();
    return readBack(id, read(), members[i].checked);
  }
  if (kind === "checkbox_group") return fillGroup(id, el, list(value), settle);
  if (kind === "checkbox" && el instanceof HTMLInputElement) {
    if (CONSENT.test(field.label) || CONSENT.test(clean(singleLabel(el)))) return refused(id);
    const on = truthy(value);
    setChecked(el, on);
    await settle();
    return readBack(id, el.checked, el.checked === on);
  }
  if (kind === "combobox") return fillCombo(id, el, text(value), settle);
  if (kind === "contenteditable") {
    setEditable(el, text(value));
    await settle();
    const got = norm(el.innerText);
    return readBack(id, got, got === norm(text(value)));
  }
  return { id, ok: false, error: `cannot fill a ${kind} field here` };
}

/** Ticks exactly the wanted options. A consent option is never ticked or unticked: asking for it is refused. */
async function fillGroup(id: string, el: HTMLElement, wanted: string[], settle: () => Promise<void>): Promise<FillResult> {
  const members = groupMembers(el, id);
  const labels = members.map(optionLabel);
  const asked = new Set(wanted.map((w) => matchText(labels, w)));
  const consent = labels.map((l) => CONSENT.test(l));
  members.forEach((m, j) => { if (!consent[j]) setChecked(m, asked.has(j)); });
  await settle();
  const got = labels.filter((_, j) => members[j].checked);
  if (consent.some((c, j) => c && asked.has(j))) return { id, ok: false, got, error: "refused" };
  if (asked.has(-1)) return { id, ok: false, got, error: "no matching option" };
  return readBack(id, got, members.every((m, j) => consent[j] || m.checked === asked.has(j)));
}

/** Types and picks an option, then reads what the combobox shows: ok when it shows the value (or an option
 *  starting with it, the brief's own match). A combobox already showing the value is left alone. */
async function fillCombo(id: string, el: HTMLElement, want: string, settle: () => Promise<void>): Promise<FillResult> {
  const ok = (got: string): boolean => !!fold(want) && fold(got).startsWith(fold(want));
  if (fold(comboValue(el)) === fold(want)) return { id, ok: true, got: comboValue(el) };
  const { picked, refused: no } = await setCombo(el, want);
  await settle();
  const got = comboValue(el);
  if (no) return { id, ok: false, got, error: "refused" };
  return ok(got) ? { id, ok: true, got } : { id, ok: false, got, error: picked ? "value did not stick" : "no matching option" };
}

// ---- user edits

/** The field an event belongs to: the nearest element on its path with data-jc-id or data-jc-group, or for
 *  an option in a popup, the combobox whose listbox that is. */
function fieldOf(e: Event): string | null {
  for (const n of e.composedPath()) {
    if (!(n instanceof HTMLElement)) continue;
    const id = n.getAttribute("data-jc-id") ?? n.getAttribute("data-jc-group");
    if (id) return id;
    if (n.getAttribute("role") === "listbox") {
      const owner = deepAll(n.ownerDocument, "[data-jc-id]").find((c) => listboxOf(c) === n);
      return owner?.getAttribute("data-jc-id") ?? null;
    }
  }
  return null;
}

/** Starts recording trusted input, change and click events on fields (once per frame). Events of a field
 *  this script is filling at that moment are not the user's. */
export function trackUserEdits(): void {
  if (tracking) return;
  tracking = true;
  const note = (e: Event): void => {
    if (!e.isTrusted) return;
    const id = fieldOf(e);
    if (id && !busy.has(id)) edited.add(id);
  };
  for (const type of ["input", "change", "click"]) document.addEventListener(type, note, true);
}

export const userEdited = (id: string): boolean => edited.has(id);
