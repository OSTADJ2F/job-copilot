/*
 * The field badge (spec §6.1): an 18px icon at a field's edge, in the overlay. `focus` (the default): only on the field
 * the pointer or the keyboard focus is in — before any scan too, when clicking it tags that field and fills it;
 * `always`: every field of the ledger; `off`: none. The background sends the badges' states (`marks`) on every change
 * of the tab's ledger; a click sends an intent, never writes a field here. Alt+J in a field opens its popover.
 * A badge never takes the focus from the field, and clicking it is not the user's edit (the overlay is ours).
 */
import { DEFAULTS, type UiSettings } from "../../shared/settings";
import type { BadgeKind, BadgeState, DocKind, FieldKind } from "../../shared/types";
import { boxOf } from "../mark";
import { deepActive, snapshotFields } from "../snapshot";
import { fieldElement } from "../widgets";
import { TICK_CSS, tickableBadge, tickOf } from "./choose";
import { addStyle, isOurs, overlayHost } from "./host";
import { closePopover as closePop, popoverBox, popoverOpen, showPopover, type Intent, type PopoverCtx } from "./popover";
import { track } from "./position";

export { badgeKindOf, badgeStateOf } from "../../shared/badges";

const GLYPH: Record<BadgeKind, string> = { idle: "◇", working: "⟳", ready: "✦", filled: "✓", inferred: "✓", ask: "?",
  failed: "!", skipped: "⊘", yours: "•", left: "–" };
const TITLE: Record<BadgeKind, string> = { idle: "Fill this field", working: "Asking Claude…", ready: "Suggestion ready — click to fill",
  filled: "Filled", inferred: "Filled — inferred", ask: "Needs your answer", failed: "Didn't stick — click to retry",
  skipped: "Skipped — click to include", yours: "Your value — kept", left: "Left as it was" };

const CSS = `.jc-badge { position: fixed; width: 18px; height: 18px; margin: 0; padding: 0; border-radius: 50%; display: none;
  align-items: center; justify-content: center; transform: translate(-50%, -50%); pointer-events: auto; cursor: pointer;
  font: 700 11px/1 system-ui, -apple-system, "Segoe UI", sans-serif; border: 1px solid #8c959f; background: #fff; color: #57606a;
  box-shadow: 0 1px 3px rgba(0,0,0,.2); }
.jc-badge:focus-visible { outline: 2px solid #0969da; outline-offset: 1px; }
.jc-ready { background: #0969da; border-color: #0969da; color: #fff; }
.jc-filled { background: #1a7f37; border-color: #1a7f37; color: #fff; }
.jc-inferred { background: #bf8700; border-color: #bf8700; color: #fff; }
.jc-ask { background: #fff8c5; border-color: #bf8700; color: #7d4e00; }
.jc-failed { background: #cf222e; border-color: #cf222e; color: #fff; }
.jc-skipped, .jc-left { color: #8c959f; }
.jc-yours { color: #1f2328; }
.jc-working { animation: jc-spin 1s linear infinite; }
@keyframes jc-spin { to { transform: translate(-50%, -50%) rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .jc-working { animation: none; } }`;

const FIELD = "input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=reset]):not([type=image]), select, textarea, [contenteditable=''], [contenteditable=true]";

let entries = new Map<string, BadgeState>();
let ui: UiSettings = DEFAULTS.ui;
let docs: DocKind[] = [];
/** Choose-fields mode: every scanned field's badge is a tick box. */
let choosing = false;
let send: (i: Intent) => void = () => {};
let frameNo = 0;
/** The field the keyboard focus is in, and the one under the pointer. */
let focused: HTMLElement | null = null;
let hovered: HTMLElement | null = null;
let styled = false;
let hoverTimer: ReturnType<typeof setTimeout> | undefined;
let hoverOpened = false;

interface Shown { btn: HTMLButtonElement; stop: () => void; anchor: HTMLElement; key: string; field: HTMLElement }
const shown = new Map<string, Shown>();

/** The frame number the IDs of this document carry (a tag made here before any scan uses it). */
export function setFrame(n: number): void { frameNo = n; }

/** The field an element belongs to: a tagged field or group, or (before any scan) a plain form control. */
export function fieldOf(target: EventTarget | null): HTMLElement | null {
  if (!(target instanceof Element) || isOurs(target)) return null;
  const tagged = target.closest<HTMLElement>("[data-jc-id]");
  if (tagged) return tagged;
  const group = target.closest<HTMLElement>("[data-jc-group]")?.getAttribute("data-jc-group");
  if (group) return fieldElement(group, target.ownerDocument) ?? null;
  const own = target.closest<HTMLElement>(FIELD);
  if (own) return own;
  const label = target.closest("label");
  return label instanceof HTMLLabelElement && label.control instanceof HTMLElement && label.control.matches(FIELD) ? label.control : null;
}

const idOf = (el: HTMLElement): string | null => el.getAttribute("data-jc-id");

/** Tags a field no scan has read yet (a snapshot of that one field) and gives its ID. */
async function tag(el: HTMLElement): Promise<string | null> {
  const id = idOf(el);
  if (id) return id;
  const fields = await snapshotFields(el.ownerDocument, frameNo, { only: { el } }).catch(() => []);
  return fields[0]?.id ?? idOf(el);
}

/** A field's ID, tagging it now when no scan has read it (the shortcuts and the right-click menu). */
export const fieldIdOf = (el: HTMLElement): Promise<string | null> => tag(el);

/** An intent for a field, tagging it first when it has no ID yet. */
async function intentFor(el: HTMLElement | null, i: Omit<Intent, "id">, id?: string | null): Promise<void> {
  const fid = id ?? (el ? await tag(el) : null);
  if (fid) send({ ...i, id: fid });
}

function ctxFor(key: string, field: HTMLElement | null): PopoverCtx {
  const id = field ? idOf(field) : key;
  const state = id ? entries.get(id) ?? null : null;
  return { state, field, docs, act: (i) => void intentFor(field, i, id), focusField: () => field?.focus({ preventScroll: true }) };
}

function anchorFor(field: HTMLElement, kind: FieldKind, id: string | null): HTMLElement {
  return id ? boxOf(field, kind, id) : field;
}

function click(key: string, field: HTMLElement): void {
  const id = idOf(field);
  const s = id ? entries.get(id) : undefined;
  if (choosing && s && id && tickableBadge(s)) { send({ action: tickOf(s).action, id }); return; }
  switch (s?.state ?? "idle") {
    case "idle":
      if (s?.kind === "file") { open(key, field, false); return; }
      void intentFor(field, { action: "fill" }, id);
      return;
    case "ready": case "failed": void intentFor(field, { action: "fill" }, id); return;
    case "skipped": void intentFor(field, { action: "include" }, id); return;
    case "ask": field.focus({ preventScroll: true }); return;
    case "working": return;
    default: open(key, field, false);
  }
}

function open(key: string, field: HTMLElement, focus: boolean): void {
  hoverOpened = false;
  showPopover(key, ctxFor(key, field), focus);
  const box = popoverBox();
  box?.addEventListener("pointerenter", () => clearTimeout(hoverTimer));
  box?.addEventListener("pointerleave", () => { if (hoverOpened) later(() => closePop(false)); });
}

const later = (go: () => void, ms = 300): void => { clearTimeout(hoverTimer); hoverTimer = setTimeout(go, ms); };

function badge(key: string, field: HTMLElement): Shown {
  if (!styled) { addStyle(CSS + TICK_CSS); styled = true; }
  const { root } = overlayHost(field.ownerDocument);
  const btn = document.createElement("button");
  const s: Shown = { btn, key, field, anchor: field, stop: () => {} };
  btn.type = "button";
  btn.tabIndex = -1;                                  // the overlay is not in the page's tab order (Alt+J reaches it)
  btn.dataset.id = key;
  btn.addEventListener("pointerdown", (e) => e.preventDefault());   // the focus stays in the field
  btn.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); clearTimeout(hoverTimer); click(key, s.field); });
  btn.addEventListener("pointerenter", () => {
    if (popoverOpen() === key) { clearTimeout(hoverTimer); return; }
    later(() => { open(key, s.field, false); hoverOpened = true; }, 400);
  });
  btn.addEventListener("pointerleave", () => {
    if (popoverOpen() === key && hoverOpened) later(() => closePop(false));
    else if (popoverOpen() !== key) clearTimeout(hoverTimer);
  });
  root.append(btn);
  return s;
}

function paint(s: Shown, field: HTMLElement): void {
  const id = idOf(field);
  const st = id ? entries.get(id) : undefined;
  const kind: BadgeKind = st?.state ?? "idle";
  const tick = choosing && st && tickableBadge(st) ? tickOf(st) : null;
  const look = tick ? { cls: tick.kind, glyph: tick.glyph, title: tick.title } : { cls: kind, glyph: GLYPH[kind], title: TITLE[kind] };
  s.btn.className = `jc-badge jc-${look.cls}`;
  s.btn.textContent = look.glyph;
  const label = st?.label ?? field.getAttribute("aria-label") ?? field.getAttribute("name") ?? "this field";
  s.btn.setAttribute("aria-label", `Job Copilot — ${label}: ${look.title}`);
  if (tick) s.btn.setAttribute("aria-pressed", String(tick.kind === "tick-on")); else s.btn.removeAttribute("aria-pressed");
  s.btn.title = look.title;
  s.btn.dataset.state = look.cls;
  const anchor = anchorFor(field, st?.kind ?? "text", id);
  if (anchor !== s.anchor || !s.btn.dataset.tracked || s.btn.dataset.side !== ui.badgeSide) {
    s.stop();
    s.anchor = anchor;
    s.btn.dataset.tracked = "1";
    s.btn.dataset.side = ui.badgeSide;
    s.stop = track({ el: anchor, side: ui.badgeSide, kind: st?.kind ?? "text", place: (b) => {
      s.btn.style.left = `${b.x}px`;
      s.btn.style.top = `${b.y}px`;
      s.btn.style.display = b.visible ? "flex" : "none";
    } });
  }
}

/** Shows the badges the setting asks for now. */
function render(): void {
  const want = new Map<string, HTMLElement>();
  if (ui.badges === "always" || (choosing && ui.badges !== "off")) {
    for (const id of entries.keys()) { const el = fieldElement(id); if (el) want.set(id, el); }
  }
  const current = ui.badges === "off" ? null : hovered ?? focused;
  if (current && current.isConnected) want.set(idOf(current) ?? "?", current);
  for (const [key, s] of shown) {
    if (want.get(key) === s.field) continue;
    s.stop(); s.btn.remove(); shown.delete(key);
    if (popoverOpen() === key) closePop(false);
  }
  for (const [key, field] of want) {
    let s = shown.get(key);
    if (!s) { s = badge(key, field); shown.set(key, s); }
    paint(s, field);
  }
}

/** The badges of this document's fields (the background's `marks`), how they show, and where their clicks go. */
export function renderMarks(list: BadgeState[], settings: UiSettings, to: (i: Intent) => void, ready: DocKind[] = docs,
  choose = false): void {
  entries = new Map(list.map((e) => [e.id, e]));
  choosing = choose;
  ui = settings;
  send = to;
  docs = ready;
  render();
}

/** The UI settings changed (no new marks). */
export function setUi(settings: UiSettings): void { ui = settings; render(); }

/** Before any scan: an idle badge on the focused field; its click tags the field and fills it. */
export function focusBadge(el: HTMLElement, to: (i: Intent) => void): void {
  send = to;
  focused = el;
  render();
}

/** Opens a field's popover (by its ID, or "?" for the untagged focused field), the focus in it. */
export function openPopover(id: string): void {
  const field = id === "?" ? focused : fieldElement(id);
  if (field) open(id, field, true);
}

export function closePopover(): void { closePop(true); }

/** Alt+J, with the focus in a field: its popover. Not the user's edit (ownership.notAnEdit). */
export const isPopoverKey = (e: KeyboardEvent): boolean =>
  e.altKey && !e.ctrlKey && !e.metaKey && (e.code === "KeyJ" || e.key === "j" || e.key === "J");

/** What is shown now (the tests' window into the closed overlay): each badge, and the popover's text and buttons. */
export function shownBadges(): { id: string; state: string; x: number; y: number; visible: boolean }[] {
  return [...shown.values()].map((s) => ({ id: s.key, state: s.btn.dataset.state ?? "", x: parseFloat(s.btn.style.left),
    y: parseFloat(s.btn.style.top), visible: s.btn.style.display === "flex" }));
}
export function popoverView(): { id: string; text: string; buttons: { text: string; x: number; y: number }[]; focused: string | null } | null {
  const box = popoverBox(), id = popoverOpen();
  if (!box || id === null) return null;
  const root = box.getRootNode() as ShadowRoot;
  return { id, text: box.textContent ?? "", focused: root.activeElement instanceof HTMLElement ? root.activeElement.textContent : null,
    buttons: [...box.querySelectorAll("button")].map((b) => { const r = b.getBoundingClientRect();
      return { text: b.textContent ?? "", x: r.left + r.width / 2, y: r.top + r.height / 2 }; }) };
}

/** Starts following focus and hover in this document; returns stop (which removes every badge). */
export function startBadges(doc: Document = document): () => void {
  const onFocus = (e: FocusEvent): void => {
    const t = e.composedPath()[0] ?? e.target;
    if (t instanceof Node && isOurs(t)) return;        // into our popover: the field keeps its badge
    focused = fieldOf(t);
    render();
  };
  const onOver = (e: PointerEvent): void => {
    const t = e.composedPath()[0] ?? e.target;
    if (t instanceof Node && isOurs(t)) return;
    const f = fieldOf(t);
    if (f === hovered) return;
    hovered = f;
    render();
  };
  const onKey = (e: KeyboardEvent): void => {
    if (!isPopoverKey(e)) return;
    const f = fieldOf(deepActive(doc));
    if (!f) return;
    e.preventDefault();
    e.stopPropagation();
    focused = f;
    render();
    openPopover(idOf(f) ?? "?");
  };
  doc.addEventListener("focusin", onFocus, true);
  doc.addEventListener("pointerover", onOver, true);
  doc.addEventListener("keydown", onKey, true);
  return () => {
    doc.removeEventListener("focusin", onFocus, true);
    doc.removeEventListener("pointerover", onOver, true);
    doc.removeEventListener("keydown", onKey, true);
    focused = hovered = null;
    entries = new Map();
    choosing = false;
    closePop(false);
    render();
  };
}
