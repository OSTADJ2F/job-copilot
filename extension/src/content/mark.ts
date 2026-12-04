import type { Field } from "../shared/types";
import { commonAncestor, labelsOf } from "./labels";
import { deepAll, shown } from "./snapshot";
import { fieldElement, groupMembers } from "./widgets";

/*
 * Outlines a field in its colour: green stated outright, amber inferred or drafted, red left for the user.
 * A CSS outline plus outline-offset, so the layout never moves. For a radio or checkbox group the chosen
 * option's box is outlined (the whole group when nothing is chosen). Each element's own inline outline is
 * restored when its mark moves.
 */

const COLORS = { green: "#16a34a", amber: "#f59e0b", red: "#dc2626" };
export type OutlineColor = keyof typeof COLORS;
const PROPS = ["outline", "outline-offset"];
const saved = new WeakMap<HTMLElement, string[]>();

/** What the user sees of an element: itself, or for a tiny stand-in (a hidden native radio) its label or wrapper. */
export function seen(el: HTMLElement): HTMLElement {
  const r = el.getBoundingClientRect();
  if (r.width >= 4 && r.height >= 4) return el;
  return labelsOf(el).find(shown) ?? (el.parentElement && shown(el.parentElement) ? el.parentElement : el);
}

/** A group option's box: the smallest element holding its input and its label, unless that holds other options too. */
function optionBox(m: HTMLInputElement, id: string): HTMLElement {
  const label = labelsOf(m).find(shown);
  let box = m.parentElement ?? m;
  while (label && !box.contains(label) && box.parentElement) box = box.parentElement;
  return box.querySelectorAll(`[data-jc-group="${CSS.escape(id)}"]`).length > 1 ? label ?? seen(m) : box;
}

function paint(e: HTMLElement, color: string, id: string): void {
  if (!saved.has(e)) saved.set(e, PROPS.flatMap((p) => [e.style.getPropertyValue(p), e.style.getPropertyPriority(p)]));
  e.style.setProperty("outline", `2px solid ${color}`, "important");
  e.style.setProperty("outline-offset", "2px", "important");
  e.setAttribute("data-jc-mark", id);
}

function unpaint(e: HTMLElement): void {
  const s = saved.get(e) ?? [];
  PROPS.forEach((p, i) => (s[2 * i] ? e.style.setProperty(p, s[2 * i], s[2 * i + 1]) : e.style.removeProperty(p)));
  saved.delete(e);
  e.removeAttribute("data-jc-mark");
}

/** The box the user sees for a field: a group's whole box (its fieldset, or what holds its options), else the field or
 *  its visible stand-in (a hidden file input's label or wrapper). */
export function boxOf(el: HTMLElement, kind: Field["kind"], id: string): HTMLElement {
  if (kind !== "radio" && kind !== "checkbox_group") return seen(el);
  const members = groupMembers(el, id);
  return el.matches("fieldset") || !members.length ? seen(el) : commonAncestor(members) as HTMLElement;
}

export function outline(field: Field, color: OutlineColor): void {
  for (const e of deepAll(document, `[data-jc-mark="${CSS.escape(field.id)}"]`)) unpaint(e);
  const el = fieldElement(field.id);
  if (!el) return;
  let boxes = [seen(el)];
  if (field.kind === "radio" || field.kind === "checkbox_group") {
    const members = groupMembers(el, field.id);
    const chosen = members.filter((m) => m.checked);
    const whole = el.matches("fieldset") || !members.length ? seen(el) : commonAncestor(members) as HTMLElement;
    boxes = chosen.length ? chosen.map((m) => optionBox(m, field.id)) : [whole];
  }
  for (const b of boxes) paint(b, COLORS[color], field.id);
}

/** Scrolls the field into the middle of the view. False when it is not on the page. */
export function scrollToField(id: string): boolean {
  const el = fieldElement(id);
  if (!el) return false;
  seen(el).scrollIntoView({ block: "center", behavior: "smooth" });
  return true;
}
