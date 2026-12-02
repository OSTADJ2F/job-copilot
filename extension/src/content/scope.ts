import type { Field } from "../shared/types";
import { commonAncestor, idText, labelsOf, lines, singleLabel } from "./labels";
import { listboxOf, shown } from "./snapshot";
import { CONSENT, CONSENT_QUESTION, fold, groupMembers } from "./widgets";

/*
 * What field fix may touch (Bounds), and what Claude is shown (scopeOf), for one field.
 *
 * Shown: the highest ancestor of the field (of all its options, for a group) that holds no other form
 * control, is at most HTML_CAP characters and is not a form, fieldset, body or html, plus the field's labels
 * outside it; a crowded group shows only its options and their labels. Context only: it grants nothing.
 *
 * Touched, an allowlist (Bounds). A click may land only on:
 * - an own part: the field element, a group's inputs, the [role=combobox] element wrapping the field's input
 *   (that element itself, nothing inside it), and the field's own <label>s. Plain content of the field or of
 *   a label (nothing interactive between it and them) counts as that part, and the click goes to the part.
 * - an option of the field's own listbox (listboxOf the FIELD: aria-controls, aria-owns, or the one open list
 *   while it is expanded) that is the closest interactive element to the hit and holds nothing interactive.
 *   A click on its plain content goes to the option itself.
 * - an answer carrier: shown, inside the widget root, not a link, form field or label, not another field's,
 *   whose visible text and aria-label (each it has; data-option or value only when it has neither) equal an
 *   answer word (the target, the field's options, Yes and No for a yes/no question or a checkbox). Before a
 *   click on one, the field's question (its labels, ARIA name, the snapshot's label, the text before its root)
 *   and every element from the carrier up to the root (text, aria-label, aria-labelledby, aria-describedby)
 *   must be clear of CONSENT and CONSENT_QUESTION.
 * Widget root: the field's nearest ancestor (past wrappers holding only the field; for a group, its inputs'
 * common ancestor) when that ancestor holds no other snapshot field (data-jc-id / data-jc-group of another
 * field) and no other control (CONTROL) besides the field, a group input, the wrapper, the own listbox and its
 * options, and answer carriers; never a form, fieldset, body or html. Otherwise the field itself (a group: none).
 * Typing and keys go to the field element only. Selectors are looked up in the own listbox, then the own
 * parts, then the answer carriers of the root, and never anywhere else.
 */

export const HTML_CAP = 8000;
const BOUNDARY = new Set(["FORM", "FIELDSET", "BODY", "HTML"]);
const FORM_CONTROLS = "input:not([type=hidden]), select, textarea, [role=combobox], [aria-haspopup=listbox],"
  + " [role=checkbox], [role=radio], [role=switch], [role=slider], [role=spinbutton], [role=textbox],"
  + " [contenteditable]:not([contenteditable=false])";
const ROLES = ["button", "checkbox", "radio", "switch", "option", "combobox", "listbox", "menuitem", "menuitemcheckbox",
  "menuitemradio", "tab", "link", "slider", "spinbutton", "textbox", "searchbox", "treeitem", "gridcell"];
/** Anything a user can operate: native interactive elements and ARIA widgets. */
export const CONTROL = ["input:not([type=hidden])", "select", "textarea", "button", "a[href]", "summary",
  "[contenteditable]:not([contenteditable=false])", "[tabindex]:not([tabindex^='-'])", "[aria-haspopup]:not([aria-haspopup=false])",
  ...ROLES.map((r) => `[role=${r}]`)].join(", ");
/** Never an answer carrier: links, form fields and labels (a label acts for its control). */
const NOT_CARRIER = "a[href], [role=link], input:not([type=button]), select, textarea, option, label";

/** A control (CONTROL), or a host whose shadow tree could hold one. */
export const isControl = (e: Element): boolean => e.matches(CONTROL) || !!e.shadowRoot;
/** `scope` itself when it matches `sel`, then its descendants that do. Throws on a bad selector. */
export const within = (scope: Element | null, sel: string): Element[] =>
  !scope ? [] : [...(scope.matches(sel) ? [scope] : []), ...scope.querySelectorAll(sel)];
const controlInside = (e: Element): boolean => [...e.querySelectorAll("*")].some(isControl);
const textOf = (e: Element): string => (e instanceof HTMLElement ? e.innerText : e.textContent) ?? "";

/** `e` is `top`, or inside it with nothing interactive in between. */
function plainIn(e: Element, top: Element): boolean {
  if (!top.contains(e)) return false;
  for (let x: Element | null = e; x && x !== top; x = x.parentElement) if (isControl(x)) return false;
  return true;
}

/** The line of text just before a list inside its own container: up to 3 ancestors, never a form, fieldset or
 *  body, so a list portaled to the end of the page (whose text before it is another question's) has none. */
function textBeforeList(lb: Element): string {
  let box: Element = lb;
  for (let i = 0; i < 3 && box.parentElement && !BOUNDARY.has(box.parentElement.tagName); i++) box = box.parentElement;
  return box === lb ? "" : lines(box, lb).at(-1) ?? "";
}

/** `p` holds `only` and nothing else: no other element, no text. */
const wrapsOnly = (p: Element, only: Element): boolean => [...p.childNodes].every((n) => n === only
  || n.nodeType === Node.COMMENT_NODE || (n.nodeType === Node.TEXT_NODE && !(n.textContent ?? "").trim()));

export class Bounds {
  readonly id: string | null;
  readonly wrapper: Element | null;
  readonly labels: HTMLElement[];

  /** `answers` are folded answer words; `members` a radio or checkbox group's inputs (`field` is then its anchor);
   *  `question` the field's label as the snapshot read it. */
  constructor(readonly field: HTMLElement | null, readonly answers: ReadonlySet<string>, readonly members: HTMLElement[] = [],
    readonly question = "") {
    this.id = field?.getAttribute("data-jc-id") ?? null;
    const input = field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement;
    const wrap = input ? field.parentElement?.closest("[role=combobox]") ?? null : null;
    this.wrapper = wrap && !BOUNDARY.has(wrap.tagName) ? wrap : null;
    this.labels = field ? [...new Set([field, ...members].flatMap((p) => labelsOf(p)))] : [];
  }

  /** The field's own listbox, while there is one. */
  listbox(): Element | null {
    try { return this.field ? listboxOf(this.field) : null; } catch { return null; }
  }

  /** The own parts selectors are looked up in: the field, its wrapper, a group's inputs, its labels. */
  parts(): Element[] {
    return this.field ? [this.field, ...(this.wrapper ? [this.wrapper] : []), ...this.members, ...this.labels] : [];
  }

  /** Part of another snapshot field. */
  private foreign(e: Element): boolean {
    const id = e.getAttribute("data-jc-id") ?? e.getAttribute("data-jc-group");
    return id !== null && id !== this.id;
  }

  /** Shown and carrying one of `words` (default: the answer words): its visible text and aria-label, each one
   *  it has, equal such a word; data-option or value count only for an element with neither (an icon button). */
  carries(e: Element, words: ReadonlySet<string> = this.answers): boolean {
    if (!words.size || e.matches(NOT_CARRIER) || e.closest("a[href], [role=link]") || this.foreign(e) || !shown(e)) return false;
    const named = [textOf(e), e.getAttribute("aria-label")].map(fold).filter(Boolean);
    const said = named.length ? named : [e.getAttribute("data-option"), e.getAttribute("value")].map(fold).filter(Boolean);
    return said.length > 0 && (named.length ? said.every((w) => words.has(w)) : said.some((w) => words.has(w)));
  }

  /** The widget root (see above), the field itself when it has none, or null for a group without one. */
  root(): Element | null {
    const f = this.field;
    if (!f) return null;
    const lb = this.listbox();
    if (this.members.length > 1) {
      const box = commonAncestor(this.members);
      return this.clean(box, lb) ? box : null;
    }
    let inner: Element = f;
    let p = f.parentElement;
    while (p && !BOUNDARY.has(p.tagName) && wrapsOnly(p, inner)) { inner = p; p = p.parentElement; }
    return p && this.clean(p, lb) ? p : f;
  }

  /** `box` holds no other snapshot field and no control but the field's own and answer carriers. */
  private clean(box: Element, lb: Element | null): boolean {
    if (BOUNDARY.has(box.tagName)) return false;
    return [box, ...box.querySelectorAll("*")].every((c) => !this.foreign(c) && (!isControl(c)
      || c === this.field || this.members.includes(c as HTMLElement) || c === this.wrapper || c === lb
      || (!!lb?.contains(c) && c.matches("[role=option]")) || this.carries(c)));
  }

  /** The own part `e` is, or is plain content of. */
  ownPartOf(e: Element): Element | null {
    if (!this.field) return null;
    if (e === this.wrapper || this.members.includes(e as HTMLElement)) return e;
    return [this.field, ...this.labels].find((top) => plainIn(e, top)) ?? null;
  }

  /** The option of the field's own list that `e` is or is plain content of, when nothing interactive is inside it. */
  listChoice(e: Element): Element | null {
    const lb = this.listbox();
    if (!lb || e === lb || !lb.contains(e)) return null;
    let o: Element | null = e;
    while (o && o !== lb && !isControl(o)) o = o.parentElement;
    return o && o !== lb && o.matches("[role=option]") && !controlInside(o) ? o : null;
  }

  /** An answer carrier inside the widget root. */
  carrier(e: Element): boolean {
    const r = this.root();
    return !!r && r.contains(e) && this.carries(e);
  }

  /** May a click land on, or be activated at, `e`. */
  allowed(e: Element): boolean {
    return !!this.ownPartOf(e) || !!this.listChoice(e) || this.carrier(e);
  }

  /** Where a click on `e` goes: the option or own part it is plain content of, else `e` itself. */
  target(e: Element): Element {
    return this.listChoice(e) ?? this.ownPartOf(e) ?? e;
  }

  /** The field's question as named outright: its labels, aria-labelledby and aria-label (a group's: none), and `question`. */
  private named(): string {
    const f = this.field;
    if (!f || this.members.length) return this.question;
    return [...labelsOf(f).map(textOf), idText(f, "aria-labelledby"), f.getAttribute("aria-label") ?? "", this.question].join(" ");
  }

  /** The field's own question asks for consent (CONSENT_QUESTION; CONSENT too for a single checkbox or switch):
   *  nothing is done to it, as fillField and fixField refuse it. */
  asksConsent(): boolean {
    const name = this.named();
    const box = !this.members.length && !!this.field?.matches("input[type=checkbox], [role=checkbox], [role=switch]");
    return CONSENT_QUESTION.test(name) || (box && CONSENT.test(name));
  }

  /** What the snapshot would read as `e`'s label (its labels, ARIA name, or the text before it). */
  private read(e: Element | null): string {
    try { return e instanceof HTMLElement ? singleLabel(e) : ""; } catch { return ""; }
  }

  /** Consent named in the field's question (named outright, or the text before its root and before it), or
   *  anywhere from `e` up to the widget root: text, aria-label, labelled-by or described-by. */
  consentAround(e: Element): boolean {
    const r = this.root();
    const asked = [this.named(), this.read(r), this.read(this.field)];
    if (asked.some((t) => CONSENT.test(t) || CONSENT_QUESTION.test(t))) return true;
    for (let x: Element | null = e; x; x = x.parentElement) {
      const t = [textOf(x), x.getAttribute("aria-label") ?? "", idText(x, "aria-labelledby"), idText(x, "aria-describedby")].join(" ");
      if (CONSENT.test(t) || CONSENT_QUESTION.test(t)) return true;
      if (x === r) break;
    }
    return false;
  }

  /** The own listbox's name, or the field's question as the snapshot reads it, asks for consent; or the text
   *  just before the list names consent (CONSENT too, as for an answer carrier). */
  listAsksConsent(): boolean {
    const lb = this.listbox();
    if (!lb) return false;
    const before = textBeforeList(lb);
    return CONSENT.test(before) || CONSENT_QUESTION.test(before) || CONSENT_QUESTION.test([lb.getAttribute("aria-label") ?? "",
      idText(lb, "aria-labelledby"), this.named(), this.read(this.field)].join(" "));
  }

  /** Where the consent and action-text walk up from `t` stops (excluded): its list, its root, or above its part. */
  stop(t: Element): Element | null {
    const lb = this.listbox();
    if (lb?.contains(t)) return lb;
    const r = this.root();
    if (r && r !== this.field && r.contains(t)) return r;
    return this.parts().find((p) => p.contains(t))?.parentElement ?? null;
  }

  /** Rule of lookup: the first element matching `sel` in the own listbox, then the own parts, then the root's
   *  answer carriers. `type` and `key` take the field only. Null when none: never another element. */
  find(sel: string, verb: "click" | "choose" | "wait_for" | "type" | "key"): Element | null {
    if (verb === "type" || verb === "key") return this.field?.matches(sel) ? this.field : null;
    const lb = this.listbox();
    const inList = within(lb, sel).find((e) => (verb !== "click" && e === lb) || !!this.listChoice(e));
    if (inList) return inList;
    const own = this.parts().flatMap((p) => within(p, sel)).find((e) => !!this.ownPartOf(e));
    if (own) return own;
    return within(this.root(), sel).find((e) => this.carrier(e)) ?? null;
  }
}

// ---- what Claude is shown

export interface FieldScope {
  /** Where wait_for watches for changes (never a permission: see Bounds). */
  lookup: HTMLElement;
  /** The context shown to Claude, at most HTML_CAP characters. */
  html: string;
}

/** Another form control inside `box`, other than the field's own parts. */
function crowded(box: Element, own: HTMLElement[]): boolean {
  return [...box.querySelectorAll(FORM_CONTROLS)].some((c) => !own.some((m) => m === c || m.contains(c) || c.contains(m)));
}

const fits = (box: HTMLElement): boolean => !BOUNDARY.has(box.tagName) && box.outerHTML.length <= HTML_CAP;

/** The context root of the elements `own` (one field's parts), or null when they share none. */
function contextRoot(own: HTMLElement[]): HTMLElement | null {
  let root: HTMLElement | null = own.length === 1 ? own[0] : commonAncestor(own) as HTMLElement;
  if (own.length > 1 && (!fits(root) || crowded(root, own))) return null;
  for (let p = root.parentElement; p && fits(p) && !crowded(p, own); p = p.parentElement) root = p;
  return root;
}

/** A window of `root`'s HTML of at most `cap` characters, around the field's own opening tag. */
function windowOf(root: HTMLElement, el: HTMLElement, cap: number): string {
  const html = root.outerHTML;
  if (html.length <= cap) return html;
  const open = (el.cloneNode(false) as HTMLElement).outerHTML.replace(/<\/[^>]+>$/, "");   // its own tag, attributes included
  const at = Math.max(0, html.indexOf(open));
  const start = Math.max(0, Math.min(html.length - cap, at - cap / 2));
  return html.slice(start, start + cap);
}

export function scopeOf(field: Field, el: HTMLElement): FieldScope {
  const group = field.kind === "radio" || field.kind === "checkbox_group" ? groupMembers(el, field.id) : [];
  if (group.length) {
    const root = contextRoot(group);
    if (root) return { lookup: root, html: windowOf(root, group[0], HTML_CAP) };
    const shown = [...new Set(group.flatMap((m) => m.closest("label") ?? [m, ...labelsOf(m)]))];
    return { lookup: commonAncestor(group) as HTMLElement, html: shown.map((e) => e.outerHTML).join("\n").slice(0, HTML_CAP) };
  }
  const root = contextRoot([el]) ?? el;
  const labels = labelsOf(el).filter((l) => !root.contains(l));
  const lead = labels.map((l) => l.outerHTML).join("\n").slice(0, HTML_CAP / 2);
  const body = windowOf(root, el, HTML_CAP - (lead ? lead.length + 1 : 0));
  return { lookup: root, html: lead ? `${lead}\n${body}` : body };
}
