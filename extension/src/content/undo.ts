import type { Field } from "../shared/types";
import { optionLabel } from "./labels";
import { DOC } from "./fill";
import { forgetSet, markTicked, ownerOf } from "./ownership";
import { afterFrames, describedField } from "./snapshot";
import { CONSENT, choices, fieldElement, groupMembers, matchText, setChecked, setCombo, setEditable, setSelect, setText } from "./widgets";

/*
 * Undo (spec §5.7): a field the extension wrote gets back what it held before, with the same widget handlers a fill
 * uses. Never a field the user changed since (it is theirs now). A file input is cleared; a combobox with nothing
 * before has its text cleared; a consent option is never touched.
 */

export interface UndoResult { id: string; ok: boolean; error?: string }
type Before = Field["value"];

const TEXT_KINDS = new Set(["text", "textarea", "email", "tel", "number", "date"]);
const blank = (v: Before): boolean => v === null || v === undefined || v === "" || v === false || (Array.isArray(v) && !v.length);
const str = (v: Before): string => (typeof v === "string" ? v : Array.isArray(v) ? v.join(", ") : "");
const fire = (el: Element, type: string): boolean => el.dispatchEvent(new Event(type, { bubbles: true, composed: true }));

/** Writes each field's `before` back, one at a time, in order. */
export async function undoItems(items: { id: string; before: Before }[]): Promise<UndoResult[]> {
  const out: UndoResult[] = [];
  for (const it of items) out.push(await undoOne(it.id, it.before));
  return out;
}

/** The background's undo command: only for this document. */
export function undoCommand(m: { kind: "undo"; doc: string; items: { id: string; before: Before }[] }): Promise<UndoResult[]> {
  return m.doc === DOC ? undoItems(m.items) : Promise.resolve([]);
}

async function undoOne(id: string, before: Before): Promise<UndoResult> {
  const field = describedField(id);
  const el = fieldElement(id);
  if (!field || !el) return { id, ok: false, error: "not found" };
  if (ownerOf(field) === "user") return { id, ok: false, error: "you changed it since" };
  try {
    await restore(field, el, before);
  } catch (e) {
    return { id, ok: false, error: String(e) };
  }
  forgetSet(id);
  await afterFrames(el.ownerDocument.defaultView ?? window);
  return { id, ok: true };
}

async function restore(field: Field, el: HTMLElement, before: Before): Promise<void> {
  const { id, kind } = field;
  if (kind === "file" && el instanceof HTMLInputElement) {
    el.value = "";
    fire(el, "input");
    fire(el, "change");
    return;
  }
  if (TEXT_KINDS.has(kind) && (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)) return setText(el, str(before));
  if (kind === "contenteditable") return setEditable(el, str(before));
  if (kind === "checkbox" && el instanceof HTMLInputElement) { setChecked(el, before === true); return; }
  if (kind === "select" && el instanceof HTMLSelectElement) {
    const opts = choices(el);
    const wanted = blank(before) ? [] : Array.isArray(before) ? before : [str(before)];
    const picks = wanted.map((w) => opts[matchText(opts.map((o) => o.text), w)]).filter((o): o is HTMLOptionElement => !!o);
    if (picks.length || el.multiple) { setSelect(el, picks.length ? picks : []); return; }
    const none = [...el.options].find((o) => o.value === "");   // the placeholder, else nothing selected
    if (none) setSelect(el, [none]);
    else { el.selectedIndex = -1; fire(el, "input"); fire(el, "change"); }
    return;
  }
  if (kind === "radio") {
    const members = groupMembers(el, id);
    if (blank(before)) {
      for (const m of members) if (m.checked) { m.checked = false; fire(m, "input"); fire(m, "change"); }
      return;
    }
    const i = matchText(members.map(optionLabel), str(before));
    if (i >= 0) setChecked(members[i], true);
    return;
  }
  if (kind === "checkbox_group") {
    const members = groupMembers(el, id);
    const labels = members.map(optionLabel);
    const was = blank(before) ? [] : Array.isArray(before) ? before : [str(before)];
    members.forEach((m, j) => {
      if (CONSENT.test(labels[j])) return;   // consent is the user's alone
      setChecked(m, was.some((w) => matchText([labels[j]], w) === 0));
      markTicked(id, labels[j], false);
    });
    return;
  }
  if (kind === "combobox") {
    if (!blank(before)) { await setCombo(el, str(before)); return; }
    const input = el instanceof HTMLInputElement ? el : el.querySelector<HTMLInputElement>("input");
    if (input) setText(input, "");
    return;
  }
  throw new Error(`cannot undo a ${kind} field here`);
}
