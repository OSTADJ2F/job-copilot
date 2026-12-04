import type { Field, FieldKind } from "../shared/types";
import { clean, groupLabel, idText, labelsOf, lines, norm, optionLabel, singleLabel, type Root } from "./labels";

/*
 * Lists every visible, enabled form field of one document (open shadow roots included).
 * Visibility: a field is skipped when disabled, inside aria-hidden, or not rendered (display:none,
 * visibility:hidden, zero size). A native radio, checkbox, file or select hidden behind a custom
 * control is kept while its <label> or its parent element is rendered.
 * IDs: data-jc-id="<frame>:<n>" on the field's element; for a radio or checkbox group on its fieldset
 * when the fieldset holds exactly the group, else on its first input. Every group member carries
 * data-jc-group="<id>". An n is never handed out twice in a document.
 * Comboboxes: options already rendered are read. Only a probing snapshot (the user asked for it) clicks a combobox
 * open, once per page lifetime (never while the user is on it), then closes it with Escape and gives focus back.
 */

interface Item { el: HTMLElement; kind: FieldKind; section: string; members?: HTMLInputElement[] }

const FIELDS = "input, select, textarea, [contenteditable]:not([contenteditable=false]), [role=combobox], button[aria-haspopup=listbox]";
const HEADINGS = "h1, h2, h3, h4, h5, h6, [role=heading]";
const NOT_FIELDS = new Set(["hidden", "submit", "button", "reset", "image", "password"]);
const TYPED: Record<string, FieldKind> = { email: "email", tel: "tel", number: "number", date: "date" };
const STAND_IN = new Set<FieldKind>(["radio", "checkbox", "file", "select"]);
const REQUIRED = /✱|^\s*\*|\*[\s:]*$/;
const PROMPT = /^(-+|(please\s+)?(select|choose|pick)\b)/i;   // "Select One", "Select...", "-- choose --"
const NOT_VALUE = "[class*=placeholder], [data-placeholder], [aria-live], [role=log], [role=status]";
const VALUE_NODES = "[class*=single-value], [class*=singleValue], [class*=multi-value], [class*=multiValue], [aria-selected=true]";
const TOGGLE = "button, svg, [class*=indicator], [class*=Indicator], [class*=toggle], [class*=Toggle]";
const CONTROLS = "input:not([type=hidden]), select, textarea, [role=combobox], [contenteditable]:not([contenteditable=false])";
const OPEN_WAIT_MS = 400;
const CLOSE_WAIT_MS = 500;
const counters = new WeakMap<Document, number>();
const probed = new WeakMap<Element, string[]>();

export function deepAll(root: Root | Element, sel: string, out: HTMLElement[] = []): HTMLElement[] {
  for (const el of root.querySelectorAll<HTMLElement>("*")) {
    if (el.matches(sel)) out.push(el);
    if (el.shadowRoot) deepAll(el.shadowRoot, sel, out);
  }
  return out;
}

function closestDeep(el: Element, sel: string): Element | null {
  for (let e: Element | null = el; e; ) {
    const hit = e.closest(sel);
    if (hit) return hit;
    const root = e.getRootNode();
    e = root instanceof ShadowRoot ? root.host : null;
  }
  return null;
}

export function shown(el: Element): boolean {
  if (!el.checkVisibility({ visibilityProperty: true })) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
}

function visible(el: HTMLElement, kind: FieldKind): boolean {
  if (el.matches(":disabled") || el.getAttribute("aria-disabled") === "true" || closestDeep(el, "[aria-hidden=true]")) return false;
  if (shown(el)) return true;
  return STAND_IN.has(kind) && (labelsOf(el).some(shown) || (!!el.parentElement && shown(el.parentElement)));
}

// ---- kinds

function isCombo(el: HTMLElement): boolean {
  const ac = el.getAttribute("aria-autocomplete");
  return el.getAttribute("role") === "combobox" || el.getAttribute("aria-haspopup") === "listbox"
    || (el instanceof HTMLInputElement && ((!!ac && ac !== "none") || !!el.parentElement?.closest("[role=combobox]")));
}

function kindOf(el: HTMLElement): FieldKind | null {
  if (el instanceof HTMLSelectElement) return "select";
  if (el instanceof HTMLTextAreaElement) return "textarea";
  if (el instanceof HTMLInputElement) {
    const t = el.type;
    if (NOT_FIELDS.has(t)) return null;
    if (t === "radio" || t === "checkbox" || t === "file") return t;
    if (isCombo(el)) return "combobox";
    return t === "search" ? null : TYPED[t] ?? "text";   // a bare search box is site search, not a question
  }
  if (isCombo(el)) return el.querySelector("input, textarea") ? null : "combobox";   // an ARIA 1.1 wrapper: its input is the field
  return el.isContentEditable ? "contenteditable" : null;
}

// ---- options and values

const selectOptions = (s: HTMLSelectElement): HTMLOptionElement[] => [...s.options].filter((o, i) =>
  !o.disabled && !o.hidden && o.value !== "" && norm(o.text) && !(i === 0 && PROMPT.test(norm(o.text))));

export function listboxOf(el: HTMLElement): Element | null {
  const root = el.getRootNode() as Root;
  const ids = `${el.getAttribute("aria-controls") ?? ""} ${el.getAttribute("aria-owns") ?? ""}`.split(/\s+/).filter(Boolean);
  for (const id of ids) {
    const t = root.getElementById(id) ?? el.ownerDocument.getElementById(id);
    const lb = t?.matches("[role=listbox]") ? t : t?.querySelector("[role=listbox]");
    if (lb) return lb;
  }
  if (el.getAttribute("aria-expanded") !== "true") return null;
  const open = deepAll(el.ownerDocument, "[role=listbox]").filter(shown);
  return open.length === 1 ? open[0] : null;
}

export const visibleOptions = (lb: Element | null): HTMLElement[] => !lb ? [] :
  [...lb.querySelectorAll<HTMLElement>("[role=option]")].filter(shown);
const optionTexts = (lb: Element | null): string[] => visibleOptions(lb).map((o) => norm(o.innerText)).filter(Boolean);

export function deepActive(doc: Document): HTMLElement | null {
  let a = doc.activeElement;
  while (a?.shadowRoot?.activeElement) a = a.shadowRoot.activeElement;
  return a as HTMLElement | null;
}

/** A mouse press and click; `focus` also focuses the element first, without scrolling the user's view. */
export function press(el: HTMLElement, focus = true): void {
  const init = { bubbles: true, cancelable: true, composed: true, button: 0 };
  el.dispatchEvent(new PointerEvent("pointerdown", init));
  el.dispatchEvent(new MouseEvent("mousedown", init));
  if (focus) el.focus({ preventScroll: true });
  el.dispatchEvent(new PointerEvent("pointerup", init));
  el.dispatchEvent(new MouseEvent("mouseup", init));
  el.dispatchEvent(new MouseEvent("click", init));
}

/** Resolves with probe()'s first truthy result after a DOM change, or its result after `ms`. A probe that
 *  throws (the page detached the element) counts as no result, so the wait always ends. */
export function waitFor<T>(el: Element, probe: () => T | null, ms: number): Promise<T | null> {
  const check = (): T | null => { try { return probe(); } catch { return null; } };
  return new Promise((resolve) => {
    const finish = (v: T | null): void => { obs.disconnect(); clearTimeout(timer); resolve(v); };
    const obs = new MutationObserver(() => { const v = check(); if (v) finish(v); });
    const timer = setTimeout(() => finish(check()), ms);
    for (const r of new Set<Node>([el.ownerDocument, el.getRootNode()])) obs.observe(r, { childList: true, subtree: true, attributes: true });
    const v = check();
    if (v) finish(v);
  });
}

/** Two animation frames and a timer turn: React widgets hand focus back to their trigger by then
 *  (Headless UI after a frame, Radix in a setTimeout). Capped, since frames don't run in background tabs. */
export function afterFrames(win: Window): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, 100);
    win.requestAnimationFrame(() => win.requestAnimationFrame(() => setTimeout(resolve, 0)));
  });
}

/** Waits for the combobox's popup to close, then for the widget to settle (focus hand-back). */
export async function settleClosed(el: HTMLElement): Promise<void> {
  const closed = (): true | null => {
    const lb = listboxOf(el);
    return el.getAttribute("aria-expanded") !== "true" || !lb || !shown(lb) ? true : null;
  };
  await waitFor(el, closed, CLOSE_WAIT_MS);
  await afterFrames(el.ownerDocument.defaultView ?? window);
}

/** Escape on the focused element, then waits for the popup to close and the widget to settle. Callers send
 *  it only when a popup is open, so a stray Escape can't reach a modal's close handler. */
export async function dismiss(el: HTMLElement): Promise<void> {
  const esc = { key: "Escape", code: "Escape", keyCode: 27, bubbles: true, cancelable: true, composed: true };
  const target = deepActive(el.ownerDocument) ?? el;
  target.dispatchEvent(new KeyboardEvent("keydown", esc));
  target.dispatchEvent(new KeyboardEvent("keyup", esc));
  await settleClosed(el);
}

/** Gives focus back to `before` (or blurs), unless the user moved it away from `el` meanwhile. */
export function restoreFocus(el: HTMLElement, before: HTMLElement | null): void {
  const doc = el.ownerDocument;
  const now = deepActive(doc);
  if (!now || now === doc.body || el.contains(now)) {
    if (before && before !== doc.body) before.focus({ preventScroll: true }); else now?.blur();
  }
}

/** Saves the window's scroll position and every scroll container's around `el`; the returned function puts
 *  back any that moved. A widget's own mousedown may focus its input without preventScroll (react-select). */
function keepScroll(el: Element): () => void {
  const win = el.ownerDocument.defaultView;
  const [x, y] = [win?.scrollX ?? 0, win?.scrollY ?? 0];
  const boxes: [Element, number, number][] = [];
  for (let e: Element | null = el.parentElement; e; ) {
    boxes.push([e, e.scrollTop, e.scrollLeft]);
    const root = e.getRootNode();
    e = e.parentElement ?? (root instanceof ShadowRoot ? root.host : null);
  }
  return () => {
    for (const [e, top, left] of boxes) if (e.scrollTop !== top || e.scrollLeft !== left) e.scrollTo(left, top);
    if (win && (win.scrollX !== x || win.scrollY !== y)) win.scrollTo(x, y);
  };
}

/** One click-open: read the options, close the popup if one opened, then give focus back and put the view
 *  back where it was. */
async function probe(el: HTMLElement): Promise<string[]> {
  const before = deepActive(el.ownerDocument);
  const restoreScroll = keepScroll(el);
  try {
    press(el);
    const found = await waitFor(el, () => { const o = optionTexts(listboxOf(el)); return o.length ? o : null; }, OPEN_WAIT_MS);
    if (found || el.getAttribute("aria-expanded") === "true") await dismiss(el);
    restoreFocus(el, before);
    return found ?? [];
  } finally {
    restoreScroll();
  }
}

/** Rendered options, else this element's earlier probe, else one probe: never while the user is on the
 *  combobox (it has focus, or its popup is open). */
async function comboOptions(el: HTMLElement, open: boolean): Promise<string[]> {
  const rendered = optionTexts(listboxOf(el));
  if (rendered.length || !open) return rendered;
  const known = probed.get(el);
  if (known) return known;
  const active = deepActive(el.ownerDocument);
  const userOnIt = (!!active && el.contains(active)) || el.getAttribute("aria-expanded") === "true";
  if (userOnIt || (el instanceof HTMLButtonElement && el.type === "submit" && el.form)) return [];
  probed.set(el, []);   // claimed now, so an overlapping snapshot doesn't probe it too
  try {
    const found = await probe(el);
    probed.set(el, found);
    return found;
  } catch (e) {   // one failing widget never fails the snapshot; a later snapshot may retry it
    probed.delete(el);
    console.debug("Job Copilot: combobox probe failed", e);
    return [];
  }
}

/** What an input combobox shows as its choice beside the input (react-select empties the input on a pick):
 *  only value-like nodes (single-value, multi-value chips, aria-selected) of its own control. The climb
 *  stops before a box holding a label or another field's control, and after the box holding its toggle,
 *  so every value node it reads belongs to this field. Label, hint and popup text never count. */
function chosenText(el: HTMLInputElement): string {
  const root = el.getRootNode() as Root;
  const ids = `${el.getAttribute("aria-labelledby") ?? ""} ${el.getAttribute("aria-describedby") ?? ""}`.split(/\s+/).filter(Boolean);
  const notValue = [...labelsOf(el), ...ids.map((id) => root.getElementById(id))].filter((e): e is HTMLElement => !!e);
  const usable = (n: Element): boolean => !n.closest("label, [role=listbox]") && !notValue.some((x) => x.contains(n));
  const foreign = (box: Element): boolean => [...box.querySelectorAll(CONTROLS)]
    .some((c) => c !== el && !c.contains(el) && !c.closest("[aria-hidden=true]"));   // not this field's own widget
  let box = el.parentElement;
  for (let i = 0; i < 3 && box && !box.matches("label") && !box.querySelector("label") && !foreign(box); i++, box = box.parentElement) {
    const found = [...box.querySelectorAll(VALUE_NODES)].filter(usable);
    const outer = found.filter((n) => !found.some((o) => o !== n && o.contains(n)));   // a chip, not also its label part
    const texts = outer.map((n) => lines(n, undefined, (x) => x.matches(NOT_VALUE)).join(" ")).filter(Boolean);
    if (texts.length) return texts.join(", ");
    if (box.querySelector(TOGGLE)) break;   // the control ends at its toggle
  }
  return "";
}

/** A combobox's current value as displayed; a prompt like "Select One" reads as "". */
export function comboValue(el: HTMLElement): string {
  if (el instanceof HTMLInputElement && el.value) return el.value;
  const t = el instanceof HTMLInputElement ? chosenText(el) : norm(el.innerText);
  const prompt = PROMPT.test(t) || el.hasAttribute("data-placeholder")
    || t === el.getAttribute("aria-placeholder") || t === el.getAttribute("placeholder");
  return prompt ? "" : t;
}

// ---- grouping, IDs, assembly

/** Radios sharing a name, checkboxes sharing a name (2 or more) or else a fieldset, become one item. */
function group(items: Item[]): Item[] {
  const nums = new Map<Node, number>();
  const num = (n: Node): number => nums.get(n) ?? (nums.set(n, nums.size), nums.size - 1);
  const named = (m: HTMLInputElement): string => `${num(m.form ?? m.getRootNode())}|${m.type}|${m.name}`;
  const counts = new Map<string, number>();
  for (const it of items) {
    if (it.kind !== "checkbox") continue;
    const k = named(it.el as HTMLInputElement);
    counts.set(k, (counts.get(k) ?? 0) + 1);
  }
  const out: Item[] = [];
  const groups = new Map<string, Item>();
  for (const it of items) {
    if (it.kind !== "radio" && it.kind !== "checkbox") { out.push(it); continue; }
    const m = it.el as HTMLInputElement;
    const fs = m.closest("fieldset");
    const key = m.name && (it.kind === "radio" || counts.get(named(m))! > 1) ? named(m) : fs ? `f${num(fs)}|${m.type}` : `e${num(m)}`;
    let g = groups.get(key);
    if (!g) { g = { ...it, members: [] }; groups.set(key, g); out.push(g); }
    g.members!.push(m);
  }
  for (const g of out) {
    if (g.kind === "checkbox" && g.members!.length > 1) g.kind = "checkbox_group";
    else if (g.kind === "checkbox") delete g.members;
  }
  return out;
}

function anchorOf(members: HTMLInputElement[]): HTMLElement {
  const fs = members[0].closest("fieldset");
  const own = fs && members.every((m) => fs.contains(m))
    && fs.querySelectorAll("input[type=radio], input[type=checkbox]").length === members.length;
  return own ? fs : members[0];
}

function nextN(doc: Document, frame: number): number {
  let n = counters.get(doc);
  if (n === undefined) {
    n = 0;
    for (const e of deepAll(doc, "[data-jc-id]")) {
      const m = /^(\d+):(\d+)$/.exec(e.getAttribute("data-jc-id") ?? "");
      if (m && Number(m[1]) === frame) n = Math.max(n, Number(m[2]) + 1);
    }
  }
  counters.set(doc, n + 1);
  return n;
}

function claimId(el: HTMLElement, frame: number, used: Set<string>): string {
  let id = el.getAttribute("data-jc-id");
  if (!id || !id.startsWith(`${frame}:`) || used.has(id)) {   // a cloned node arrives with its original's ID
    id = `${frame}:${nextN(el.ownerDocument, frame)}`;
    el.setAttribute("data-jc-id", id);
  }
  used.add(id);
  return id;
}

/** A field's current value as the snapshot reads it, without opening anything (a file field: the first file's name). */
export function readValue(kind: FieldKind, el: HTMLElement, members?: HTMLInputElement[]): Field["value"] {
  if (members) {
    const options = members.map(optionLabel);
    const on = members.map((m) => m.checked);
    return kind === "radio" ? options[on.indexOf(true)] ?? null : options.filter((_, i) => on[i]);
  }
  if (el instanceof HTMLSelectElement) {
    const picked = selectOptions(el).filter((o) => o.selected).map((o) => norm(o.text));
    return el.multiple ? picked : picked[0] ?? "";
  }
  if (kind === "combobox") return comboValue(el);
  if (el instanceof HTMLInputElement) return kind === "checkbox" ? el.checked : kind === "file" ? el.files?.[0]?.name ?? "" : el.value;
  return el instanceof HTMLTextAreaElement ? el.value : norm(el.innerText);
}

/** A field as it is now: a combobox reports only the options already rendered. Tags it. */
function describeNow(it: Item, frame: number, used: Set<string>): Field {
  const { el, kind, members } = it;
  const anchor = members ? anchorOf(members) : el;
  const id = claimId(anchor, frame, used);
  for (const m of members ?? []) if (m.getAttribute("data-jc-group") !== id) m.setAttribute("data-jc-group", id);
  const raw = members ? groupLabel(members) : singleLabel(el);
  const required = REQUIRED.test(raw) || [anchor, ...(members ?? [])]
    .some((e) => (e as HTMLInputElement).required === true || e.getAttribute("aria-required") === "true");
  const f: Field = { id, frame, kind, label: clean(raw), required, value: null };
  if (it.section) f.section = it.section;
  const help = norm(idText(anchor, "aria-describedby"));
  if (help) f.help = help;
  f.value = readValue(kind, el, members);
  if (members) f.options = members.map(optionLabel);
  else if (el instanceof HTMLSelectElement) f.options = selectOptions(el).map((o) => norm(o.text));
  else if (kind === "combobox") f.options = optionTexts(listboxOf(el));
  else if (el instanceof HTMLInputElement && el.accept && kind === "file") f.accept = el.accept;
  const max = (el as HTMLInputElement).maxLength;
  if (max > 0) f.maxlength = max;
  return f;
}

async function describe(it: Item, frame: number, used: Set<string>, open: boolean): Promise<Field> {
  const f = describeNow(it, frame, used);
  if (it.kind === "combobox" && open) f.options = await comboOptions(it.el, true);
  return f;
}

const bare = (s: string): string => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
/** The tagged element still asks the question the snapshot described: the same kind, and a label that is the same
 *  one give or take its wording around it ("Email" / "Email address"). A page that renders its next question into
 *  the same element keeps our tag on it, and a value for the old question must not go in. */
export function sameField(field: Field, el: HTMLElement): boolean {
  let kind: FieldKind | null, raw: string;
  if (field.kind === "radio" || field.kind === "checkbox_group") {
    const members = deepAll(el.ownerDocument, "input[data-jc-group]")
      .filter((m) => m.getAttribute("data-jc-group") === field.id) as HTMLInputElement[];
    if (!members.length) return false;
    kind = field.kind === "radio" ? kindOf(members[0]) : members.every((m) => m.type === "checkbox") ? "checkbox_group" : null;
    raw = groupLabel(members);
  } else {
    kind = kindOf(el);
    raw = singleLabel(el);
  }
  if (kind !== field.kind) return false;
  const was = bare(field.label), now = bare(clean(raw));
  return !was || !now || now.includes(was) || was.includes(now);
}

const described = new Map<string, Field>();
const watchers: ((fields: Field[]) => void)[] = [];
/** The field as a snapshot in this frame last described it. */
export const describedField = (id: string): Field | undefined => described.get(id);
/** A snapshot of this document has tagged fields (an application form), whether or not they are still on the page. */
export const heldFields = (): boolean => described.size > 0;
/** `cb` gets every snapshot's fields in this frame, once they carry their IDs. */
export const onDescribed = (cb: (fields: Field[]) => void): void => { watchers.push(cb); };

const CHROME = "header, nav, footer, [role=banner], [role=navigation], [role=search], [role=contentinfo]";
const isSubmit = (el: HTMLElement): boolean => el instanceof HTMLInputElement ? /^(submit|image)$/i.test(el.type)
  : el instanceof HTMLButtonElement && ((el.getAttribute("type") ?? "").toLowerCase() === "submit" || (el.type === "submit" && !!el.form));

/** A cheap count for form detection, with the snapshot's visibility rule and never opening anything: visible
 *  fields outside site chrome (header, nav, search...; a radio or checkbox group counts once), and whether a
 *  file input and a shown submit button are among them. */
export function formSignals(root: Document | Element): { fields: number; file: boolean; submit: boolean } {
  const groups = new Set<string>();
  const out = { fields: 0, file: false, submit: false };
  for (const el of deepAll(root, `${FIELDS}, button, input[type=submit], input[type=image]`)) {
    if (closestDeep(el, CHROME)) continue;
    if (isSubmit(el)) { out.submit ||= shown(el); continue; }
    const kind = kindOf(el);
    if (!kind || !visible(el, kind)) continue;
    const name = (el as HTMLInputElement).name;
    if ((kind === "radio" || kind === "checkbox") && name) {
      if (groups.has(`${kind}|${name}`)) continue;
      groups.add(`${kind}|${name}`);
    }
    out.fields++;
    out.file ||= kind === "file";
  }
  return out;
}

/** The visible fields of `doc` as items (radio and checkbox groups as one), in document order, with their sections.
 *  Reads only: nothing is tagged or opened. */
function collect(doc: Document): Item[] {
  const items: Item[] = [];
  let section = "";
  for (const el of deepAll(doc, `${FIELDS}, ${HEADINGS}`)) {
    if (el.matches(HEADINGS)) {
      const t = norm(el.innerText);
      if (t && shown(el)) section = t;
      continue;
    }
    const kind = kindOf(el);
    if (kind && visible(el, kind)) items.push({ el, kind, section });
  }
  return group(items);
}

/** The ID an item already carries (from an earlier snapshot of this document), or null. */
const taggedId = (it: Item): string | null => (it.members ? anchorOf(it.members) : it.el).getAttribute("data-jc-id");

/** The item holding element `el` (the field itself, a group member, or an element inside either). */
const holds = (it: Item, el: Element): boolean =>
  it.el === el || it.el.contains(el) || !!it.members?.some((m) => m === el || m.contains(el))
  || (!!it.members && anchorOf(it.members).contains(el));

export interface SnapshotOpts {
  /** Click a combobox open (once per element) when none of its options are rendered. Default false: a combobox
   *  reports only the options already on the page. */
  probe?: boolean;
  /** "fresh": only fields no snapshot of this document has tagged yet; {id}: that field; {el}: the field holding it. */
  only?: "fresh" | { id: string } | { el: Element };
}

/** Every visible, enabled field of `doc` (or the ones `only` names), in document order. */
export async function snapshotFields(doc: Document, frame: number, { probe = false, only }: SnapshotOpts = {}): Promise<Field[]> {
  let items = collect(doc);
  if (only === "fresh") items = items.filter((it) => !taggedId(it));
  else if (only && "id" in only) items = items.filter((it) => taggedId(it) === only.id);
  else if (only && "el" in only) items = items.filter((it) => holds(it, only.el)).slice(0, 1);
  const used = new Set<string>();
  const fields: Field[] = [];
  for (const it of items) {
    if (it.el.isConnected) fields.push(await describe(it, frame, used, probe));   // a probe's re-render may drop later fields
  }
  for (const f of fields) described.set(f.id, f);
  for (const cb of watchers) cb(fields);
  return fields;
}

/** Every visible, enabled field of `doc` at once, never probed: the passive scan at a submit click, done before the
 *  click's default action can take the page away. */
export function snapshotNow(doc: Document, frame: number): Field[] {
  const used = new Set<string>();
  const fields = collect(doc).filter((it) => it.el.isConnected).map((it) => describeNow(it, frame, used));
  for (const f of fields) described.set(f.id, f);
  for (const cb of watchers) cb(fields);
  return fields;
}

/** Visible fields, the ones no snapshot tagged yet, and the tagged ones still on the page. No tagging, no probing. */
export function freshCount(doc: Document): { fields: number; fresh: number; kept: number } {
  const items = collect(doc);
  const fresh = items.filter((it) => !taggedId(it)).length;
  return { fields: items.length, fresh, kept: items.length - fresh };
}

/** A rendered password field: the page is a sign-in page, not an application form. */
export function hasPassword(doc: Document): boolean {
  return deepAll(doc, "input[type=password]").some((el) => shown(el) && !closestDeep(el, "[aria-hidden=true]"));
}
