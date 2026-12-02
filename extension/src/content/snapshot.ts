import type { Field, FieldKind } from "../shared/types";

/*
 * Lists every visible, enabled form field of one document (open shadow roots included).
 * Visibility: a field is skipped when disabled, inside aria-hidden, or not rendered (display:none,
 * visibility:hidden, zero size). A native radio, checkbox, file or select hidden behind a custom
 * control is kept while its <label> or its parent element is rendered.
 * IDs: data-jc-id="<frame>:<n>" on the field's element; for a radio or checkbox group on its fieldset
 * when the fieldset holds exactly the group, else on its first input. Every group member carries
 * data-jc-group="<id>". An n is never handed out twice in a document.
 */

type Root = Document | ShadowRoot;
interface Item { el: HTMLElement; kind: FieldKind; section: string; members?: HTMLInputElement[] }

const FIELDS = "input, select, textarea, [contenteditable]:not([contenteditable=false]), [role=combobox], button[aria-haspopup=listbox]";
const HEADINGS = "h1, h2, h3, h4, h5, h6, [role=heading]";
const NO_TEXT = "script, style, noscript, template, select, option, textarea, button, input, [role=listbox]";
const NOT_FIELDS = new Set(["hidden", "submit", "button", "reset", "image", "password"]);
const TYPED: Record<string, FieldKind> = { email: "email", tel: "tel", number: "number", date: "date" };
const STAND_IN = new Set<FieldKind>(["radio", "checkbox", "file", "select"]);
const REQUIRED = /✱|^\s*\*|\*[\s:]*$/;
const PLACEHOLDER = /^(select|choose|please select|--)/i;
const OPEN_WAIT_MS = 400;
const counters = new WeakMap<Document, number>();

const norm = (s: string | null | undefined): string => (s ?? "").replace(/\s+/g, " ").trim();
const clean = (s: string): string => norm(s.replace(/✱/g, "")).replace(/^\*\s*/, "").replace(/[\s*:]+$/, "");
const inline = (el: Element): boolean => /^(inline|contents)/.test(getComputedStyle(el).display);

function deepAll(root: Root, sel: string, out: HTMLElement[] = []): HTMLElement[] {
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

function shown(el: Element): boolean {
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

// ---- labels

/** Rendered text of `root` as lines (block elements break lines), up to `stop`. Text inside aria-hidden
 *  parts is dropped, except required marks. */
function lines(root: Element, stop?: Element): string[] {
  const out = [""];
  let done = false;
  const walk = (n: Node, ariaHidden: boolean): void => {
    if (done) return;
    if (n === stop) { done = true; return; }
    if (n.nodeType === Node.TEXT_NODE) {
      if (!ariaHidden || /^[\s*✱]*$/.test(n.textContent ?? "")) out[out.length - 1] += n.textContent;
      return;
    }
    if (!(n instanceof HTMLElement) || n.matches(NO_TEXT) || (n !== root && !n.checkVisibility({ visibilityProperty: true }))) return;
    const block = n.tagName === "BR" || !inline(n);
    if (block) out.push("");
    for (const c of n.childNodes) walk(c, ariaHidden || n.getAttribute("aria-hidden") === "true");
    if (block) out.push("");
  };
  walk(root, false);
  return out.map(norm).filter(Boolean);
}

function labelsOf(el: HTMLElement): HTMLElement[] {
  const own = (el as HTMLInputElement).labels;
  if (own?.length) return [...own];
  if (!el.id) return [];
  return [...(el.getRootNode() as Root).querySelectorAll<HTMLElement>(`label[for="${CSS.escape(el.id)}"]`)];
}

/** A wrapping label's first line before its control (the rest is the widget's own text), else all of it. */
const labelText = (label: HTMLElement, el: HTMLElement): string =>
  (label.contains(el) && lines(label, el)[0]) || lines(label).join(" ");

function idText(el: Element, attr: string): string {
  const root = el.getRootNode() as Root;
  return (el.getAttribute(attr) ?? "").split(/\s+/).filter(Boolean).map((id) => root.getElementById(id))
    .map((e) => (e ? lines(e).join(" ") || e.textContent || "" : "")).join(" ");
}

function ariaName(el: Element): string {
  const by = idText(el, "aria-labelledby");
  return norm(by) ? by : el.getAttribute("aria-label") ?? "";
}

/** The nearest rendered text before `anchor` within the 3rd ancestor of `base`, as the line holding it.
 *  Buttons, options and the labels of other controls don't count. */
function preceding(anchor: Element, base: Element): string {
  let scope = base;
  for (let i = 0; i < 3 && scope.parentElement; i++) scope = scope.parentElement;
  const walker = anchor.ownerDocument.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
  walker.currentNode = anchor;
  for (let t = walker.previousNode(); t; t = walker.previousNode()) {
    const p = t.parentElement;
    if (!p || !norm(t.textContent).replace(/[*✱:]/g, "") || p.closest(`${NO_TEXT}, [aria-hidden=true]`)
      || p.closest("label")?.control || !p.checkVisibility({ visibilityProperty: true })) continue;
    let line: Element = p;
    while (line !== scope && line.parentElement && inline(line)) line = line.parentElement;
    return (line.contains(anchor) ? lines(line, anchor) : lines(line)).at(-1) ?? "";
  }
  return "";
}

/** Last resort: the first line of text around the field. */
function around(el: Element): string {
  let a: Element | null = el.parentElement;
  for (let i = 0; i < 3 && a; i++, a = a.parentElement) {
    const first = lines(a)[0];
    if (first) return first;
  }
  return "";
}

function singleLabel(el: HTMLElement): string {
  for (const l of labelsOf(el)) {
    const t = labelText(l, el);
    if (t) return t;
  }
  const aria = ariaName(el);
  if (norm(aria)) {   // a part of a named group, like a date's "Month", reads "<group> (<part>)"
    const group = el.parentElement?.closest("[role=group]");
    const name = group ? clean(ariaName(group)) : "";
    return name && name !== clean(aria) ? `${name} (${clean(aria)})` : aria;
  }
  return preceding(el, el) || el.getAttribute("placeholder") || el.getAttribute("title") || around(el);
}

function commonAncestor(els: Element[]): Element {
  let a = els[0];
  while (a.parentElement && !els.every((e) => a.contains(e))) a = a.parentElement;
  return a;
}

function groupLabel(members: HTMLInputElement[]): string {
  const box = members[0].closest("fieldset, [role=radiogroup], [role=group]");
  if (box && members.every((m) => box.contains(m))) {
    const legend = box.querySelector(":scope > legend");
    const t = ariaName(box) || (legend ? lines(legend).join(" ") : "");
    if (norm(t)) return t;
  }
  return preceding(members[0], commonAncestor(members));
}

function optionLabel(m: HTMLInputElement): string {
  for (const l of labelsOf(m)) {
    const t = clean(labelText(l, m));
    if (t) return t;
  }
  return clean(ariaName(m)) || m.value;
}

// ---- options

const selectOptions = (s: HTMLSelectElement): HTMLOptionElement[] => [...s.options].filter((o, i) =>
  !o.disabled && !o.hidden && o.value !== "" && norm(o.text) && !(i === 0 && PLACEHOLDER.test(norm(o.text))));

function listboxOf(el: HTMLElement): Element | null {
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

const optionTexts = (lb: Element | null): string[] => !lb ? [] :
  [...lb.querySelectorAll<HTMLElement>("[role=option]")].filter(shown).map((o) => norm(o.innerText)).filter(Boolean);

function deepActive(doc: Document): HTMLElement | null {
  let a = doc.activeElement;
  while (a?.shadowRoot?.activeElement) a = a.shadowRoot.activeElement;
  return a as HTMLElement | null;
}

function press(el: HTMLElement): void {
  const init = { bubbles: true, cancelable: true, composed: true, button: 0 };
  el.dispatchEvent(new PointerEvent("pointerdown", init));
  el.dispatchEvent(new MouseEvent("mousedown", init));
  el.focus({ preventScroll: true });   // the user's view stays put
  el.dispatchEvent(new PointerEvent("pointerup", init));
  el.dispatchEvent(new MouseEvent("mouseup", init));
  el.dispatchEvent(new MouseEvent("click", init));
}

/** Resolves with probe()'s first truthy result after a DOM change, or its result after `ms`. */
function waitFor<T>(el: Element, probe: () => T | null, ms: number): Promise<T | null> {
  return new Promise((resolve) => {
    const finish = (v: T | null): void => { obs.disconnect(); clearTimeout(timer); resolve(v); };
    const obs = new MutationObserver(() => { const v = probe(); if (v) finish(v); });
    const timer = setTimeout(() => finish(probe()), ms);
    for (const r of new Set<Node>([el.ownerDocument, el.getRootNode()])) obs.observe(r, { childList: true, subtree: true, attributes: true });
    const v = probe();
    if (v) finish(v);
  });
}

/** Options already rendered, or else after one click-open; then Escape (only if a popup opened, so a
 *  stray Escape can't reach a modal's close handler) and focus goes back. */
async function comboOptions(el: HTMLElement): Promise<string[]> {
  const rendered = optionTexts(listboxOf(el));
  if (rendered.length || (el instanceof HTMLButtonElement && el.type === "submit" && el.form)) return rendered;
  const doc = el.ownerDocument;
  const before = deepActive(doc);
  press(el);
  const found = await waitFor(el, () => { const o = optionTexts(listboxOf(el)); return o.length ? o : null; }, OPEN_WAIT_MS);
  if (found || el.getAttribute("aria-expanded") === "true") {
    const esc = { key: "Escape", code: "Escape", keyCode: 27, bubbles: true, cancelable: true, composed: true };
    const target = deepActive(doc) ?? el;
    target.dispatchEvent(new KeyboardEvent("keydown", esc));
    target.dispatchEvent(new KeyboardEvent("keyup", esc));
  }
  if (before && before !== doc.body) before.focus({ preventScroll: true }); else deepActive(doc)?.blur();
  return found ?? [];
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

async function describe(it: Item, frame: number, used: Set<string>): Promise<Field> {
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
  if (members) {
    const options = members.map(optionLabel);
    const on = members.map((m) => m.checked);
    f.options = options;
    f.value = kind === "radio" ? options[on.indexOf(true)] ?? null : options.filter((_, i) => on[i]);
  } else if (el instanceof HTMLSelectElement) {
    const opts = selectOptions(el);
    const picked = opts.filter((o) => o.selected).map((o) => norm(o.text));
    f.options = opts.map((o) => norm(o.text));
    f.value = el.multiple ? picked : picked[0] ?? "";
  } else if (el instanceof HTMLInputElement) {
    f.value = kind === "checkbox" ? el.checked : kind === "file" ? el.files?.[0]?.name ?? "" : el.value;
    if (el.accept && kind === "file") f.accept = el.accept;
  } else {
    f.value = el instanceof HTMLTextAreaElement ? el.value : norm(el.innerText);
  }
  if (kind === "combobox") f.options = await comboOptions(el);
  const max = (el as HTMLInputElement).maxLength;
  if (max > 0) f.maxlength = max;
  return f;
}

/** Every visible, enabled field of `doc`, in document order. Comboboxes may be opened once to read options. */
export async function snapshotFields(doc: Document, frame: number): Promise<Field[]> {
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
  const used = new Set<string>();
  const fields: Field[] = [];
  for (const it of group(items)) fields.push(await describe(it, frame, used));
  return fields;
}

/** A rendered password field: the page is a sign-in page, not an application form. */
export function hasPassword(doc: Document): boolean {
  return deepAll(doc, "input[type=password]").some((el) => shown(el) && !closestDeep(el, "[aria-hidden=true]"));
}
