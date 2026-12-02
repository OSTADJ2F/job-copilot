import type { Field } from "../shared/types";
import { commonAncestor } from "./labels";
import { groupMembers } from "./widgets";

/*
 * Which part of the page Claude sees and may act on for one field: its container. The container is the
 * nearest ancestor of the field's whole widget that has more than one child (so it holds the label and the
 * trigger) and whose HTML fits in HTML_CAP. It is never a form, fieldset, body or html, and never climbs
 * past one of them; when there is no such ancestor the widget itself is the container.
 */

export const HTML_CAP = 8000;
const BOUNDARY = new Set(["FORM", "FIELDSET", "BODY", "HTML"]);

/** The field's own widget: the element, or for a radio / checkbox group the smallest element holding every option. */
function widgetOf(field: Field, el: HTMLElement): HTMLElement {
  if (field.kind !== "radio" && field.kind !== "checkbox_group") return el;
  const members = groupMembers(el, field.id);
  return members.length ? commonAncestor(members) as HTMLElement : el;
}

export function containerOf(field: Field, el: HTMLElement): HTMLElement {
  const widget = widgetOf(field, el);
  for (let c = widget.parentElement; c && !BOUNDARY.has(c.tagName); c = c.parentElement) {
    if (c.outerHTML.length > HTML_CAP) break;   // every ancestor above is larger still
    if (c.children.length > 1) return c;
  }
  return widget;
}

/** The container's HTML, at most HTML_CAP characters: all of it, or a window of it around the field's own tag. */
export function htmlOf(container: HTMLElement, el: HTMLElement): string {
  const html = container.outerHTML;
  if (html.length <= HTML_CAP) return html;
  const open = (el.cloneNode(false) as HTMLElement).outerHTML.replace(/<\/[^>]+>$/, "");   // its own tag, attributes included
  const at = html.indexOf(open);
  const start = Math.max(0, Math.min(html.length - HTML_CAP, (at < 0 ? 0 : at) - HTML_CAP / 2));
  return html.slice(start, start + HTML_CAP);
}
