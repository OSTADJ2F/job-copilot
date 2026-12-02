import type { Field, PlanItem } from "../shared/types";
import { clean, norm, optionLabel, singleLabel } from "./labels";
import { comboValue } from "./snapshot";
import { CONSENT, fold, forbidden, groupMembers, matchText, readSelect } from "./widgets";

/*
 * The two rules fillField and fixField share, so a field is judged the same way whichever fills it.
 * refusal: what is never touched or never attempted (password, submit-type and submit/next buttons, a
 * consent-labelled checkbox, a consent value for a select, radio or combobox, a consent option asked of a
 * checkbox group when `strictGroup`) and an empty value, which touches nothing.
 * checkValue: what the page shows now, and whether that is exactly the value (case and spacing aside only
 * where the widget's own options are matched, never in typed text).
 */

export type Value = PlanItem["value"];

/** A question that asks for consent, whatever its kind: the answer is the user's alone. Keep in step with fill_plan.py. */
const CONSENT_QUESTION = /privacy|terms (of|and)|consent|acknowledg|certif|data (processing|retention)|\bI (agree|accept)\b/i;
const TEXT_KINDS = new Set(["text", "textarea", "email", "tel", "number", "date"]);

export const text = (v: Value): string => (Array.isArray(v) ? v.join(", ") : String(v));
export const list = (v: Value): string[] => (Array.isArray(v) ? v : [String(v)]);
export const truthy = (v: Value): boolean => v === true || /^(true|yes|on|checked)$/i.test(String(v));
/** No value to write: missing, blank, or (for a single-value field) an empty list. [] for a multi-value
 *  field means "none of them". */
const empty = (v: Value, multi: boolean): boolean => v === undefined || v === null
  || (Array.isArray(v) ? !multi && !v.some((s) => norm(s)) : typeof v === "string" && !norm(v));

export const isMulti = (field: Field, el: HTMLElement): boolean =>
  field.kind === "checkbox_group" || (el instanceof HTMLSelectElement && el.multiple);

export function refusal(field: Field, el: HTMLElement, value: Value, strictGroup = false): "refused" | "no value" | null {
  if ((el instanceof HTMLInputElement && el.type === "password") || forbidden(el)) return "refused";
  if (empty(value, isMulti(field, el))) return "no value";
  if (CONSENT_QUESTION.test(field.label)) return "refused";
  if (field.kind === "checkbox" && (CONSENT.test(field.label) || CONSENT.test(clean(singleLabel(el))))) return "refused";
  const choice = field.kind === "select" || field.kind === "radio" || field.kind === "combobox"
    || (strictGroup && field.kind === "checkbox_group");
  if (choice && list(value).some((v) => CONSENT.test(v))) return "refused";
  return null;
}

/** What the field shows now (`got`) and whether it is exactly `value`. A custom checkbox shows aria-checked. */
export function checkValue(field: Field, el: HTMLElement, value: Value): { ok: boolean; got: unknown } {
  const { id, kind } = field;
  if (TEXT_KINDS.has(kind) && (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)) {
    return { ok: el.value === text(value), got: el.value };
  }
  if (kind === "select" && el instanceof HTMLSelectElement) {
    const wanted = el.multiple ? list(value) : [text(value)];
    const got = readSelect(el);
    return { ok: got.length === wanted.length && wanted.every((w) => got.some((g) => fold(g) === fold(w))),
      got: el.multiple ? got : got[0] ?? "" };
  }
  if (kind === "radio") {
    const members = groupMembers(el, id);
    const labels = members.map(optionLabel);
    const i = matchText(labels, text(value));
    return { ok: i >= 0 && members[i].checked, got: labels[members.findIndex((m) => m.checked)] ?? null };
  }
  if (kind === "checkbox_group") {
    const members = groupMembers(el, id);
    const labels = members.map(optionLabel);
    const picks = list(value).map((w) => matchText(labels, w));
    const asked = new Set(picks);
    return { ok: !picks.includes(-1) && members.every((m, j) => CONSENT.test(labels[j]) || m.checked === asked.has(j)),
      got: labels.filter((_, j) => members[j].checked) };
  }
  if (kind === "checkbox") {
    const got = el instanceof HTMLInputElement ? el.checked : el.getAttribute("aria-checked") === "true";
    return { ok: got === truthy(value), got };
  }
  if (kind === "combobox") {
    const got = comboValue(el);
    return { ok: fold(got) === fold(text(value)), got };
  }
  if (kind === "contenteditable") {
    const got = norm(el.innerText);
    return { ok: got === norm(text(value)), got };
  }
  return { ok: false, got: undefined };
}
