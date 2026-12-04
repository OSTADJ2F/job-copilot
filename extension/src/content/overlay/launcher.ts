/*
 * The launcher (spec §6.2): a small pill at the bottom-right of the top frame, shown when a posting or a form is noticed.
 * One line of what is going on, the one or two buttons that fit, and a ▾ menu with everything else. Draggable by its
 * body; where it was dropped is remembered (ui.launcherPos). `ui.launcher: false`, or the site Off, removes it.
 * Every button sends an intent to the background; nothing on the page is written here.
 */
import type { PresetName, UiSettings } from "../../shared/settings";
import type { LauncherState } from "../../shared/types";
import { addStyle, overlayHost } from "./host";
import type { Intent } from "./popover";

export type LauncherSend = (i: Intent) => Promise<unknown> | void;

const CSS = `.jc-launcher { position: fixed; pointer-events: auto; display: flex; flex-direction: column; gap: 6px; min-width: 200px;
  max-width: 320px; padding: 8px 10px; border-radius: 12px; background: #fff; color: #1f2328; border: 1px solid #d0d7de;
  box-shadow: 0 6px 24px rgba(0,0,0,.18); font: 13px/1.35 system-ui, -apple-system, "Segoe UI", sans-serif; cursor: grab;
  user-select: none; touch-action: none; }
.jc-launcher.jc-dragging { cursor: grabbing; }
.jc-launcher .jc-line { display: flex; align-items: center; gap: 6px; }
.jc-launcher .jc-mark { color: #0969da; }
.jc-launcher .jc-text { flex: 1; }
.jc-launcher .jc-note { color: #9a6700; }
.jc-launcher .jc-row { display: flex; gap: 6px; flex-wrap: wrap; }
.jc-launcher button { font: inherit; border: 1px solid #d0d7de; border-radius: 6px; background: #f6f8fa; color: #1f2328;
  padding: 3px 10px; cursor: pointer; }
.jc-launcher button.jc-primary { background: #0969da; border-color: #0969da; color: #fff; }
.jc-launcher button.jc-danger { background: #cf222e; border-color: #cf222e; color: #fff; }
.jc-launcher button.jc-more { padding: 3px 6px; }
.jc-launcher button:focus-visible { outline: 2px solid #0969da; outline-offset: 2px; }
.jc-launcher .jc-menu { display: flex; flex-direction: column; gap: 2px; border-top: 1px solid #d0d7de; padding-top: 6px; }
.jc-launcher .jc-menu button { text-align: left; background: transparent; border-color: transparent; }
.jc-launcher .jc-menu .jc-sub { color: #57606a; padding: 4px 10px 0; }
@media (prefers-color-scheme: dark) {
  .jc-launcher { background: #161b22; color: #e6edf3; border-color: #30363d; }
  .jc-launcher button { background: #21262d; color: #e6edf3; border-color: #30363d; }
  .jc-launcher .jc-menu { border-color: #30363d; } .jc-launcher .jc-note { color: #d29922; }
}`;

const MODES: { mode: PresetName; label: string }[] = [
  { mode: "manual", label: "Manual" }, { mode: "assist", label: "Assist" }, { mode: "auto", label: "Auto" }, { mode: "off", label: "Off" },
];
const RUNS: Record<string, string> = { scan: "Reading the form", suggest: "Suggesting", fill: "Filling" };
const PANEL_HINT = "Click the toolbar icon to open the panel";

interface Btn { text: string; intent?: Intent; kind?: "primary" | "danger"; go?: () => void }

let box: HTMLElement | null = null;
let menuOpen = false;
let note = "";
let last: { s: LauncherState | null; ui: UiSettings; send: LauncherSend; savePos: (p: { x: number; y: number }) => void;
  hide: () => void } | null = null;
let styled = false;

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** The line and the buttons for a state. */
export function launcherLine(s: LauncherState): { text: string; buttons: Btn[] } {
  const run = s.run;
  if (s.paused) return { text: "Paused on this tab", buttons: [{ text: "Resume", intent: { action: "unpause_tab" }, kind: "primary" }] };
  if (run?.paused) {
    return { text: "Paused — you're editing", buttons: [{ text: `Resume (${run.total - run.done} left)`, intent: { action: "resume" }, kind: "primary" }] };
  }
  if (run) {
    return { text: `${RUNS[run.kind] ?? "Working"} ${run.done} / ${run.total}`, buttons: [{ text: "Stop", intent: { action: "stop" }, kind: "danger" }] };
  }
  if (s.choosing) {
    return { text: `${s.selected ?? 0} selected`, buttons: [{ text: "Fill selected", intent: { action: "fill_selected" }, kind: "primary" },
      { text: "All", intent: { action: "select" } }, { text: "None", intent: { action: "unselect" } },
      { text: "Done", intent: { action: "choose_off" } }] };
  }
  if (!s.form) return { text: "Job posting found", buttons: [{ text: "Open side panel", intent: { action: "open_panel" } }] };
  if (!s.scanned) return { text: `Form found · ${plural(s.fields, "field")}`, buttons: [{ text: "Scan", intent: { action: "scan" }, kind: "primary" }] };
  if (s.fresh > 0) return { text: `${plural(s.fresh, "new field")}`, buttons: [{ text: "Scan new", intent: { action: "scan_fresh" }, kind: "primary" }] };
  if (s.ready > 0) {
    return { text: `${s.ready} ready · ${s.needs} need${s.needs === 1 ? "s" : ""} you`,
      buttons: [{ text: `Fill ${s.ready}`, intent: { action: "fill_selected" }, kind: "primary" }, { text: "Choose", intent: { action: "choose_on" } }] };
  }
  if (s.filled > 0 && s.lastRun !== undefined) return { text: `Filled ${s.filled}`, buttons: [{ text: "Undo", intent: { action: "undo_last" } }] };
  if (s.needs > 0) return { text: `${s.needs} need${s.needs === 1 ? "s" : ""} you`, buttons: [{ text: "Open side panel", intent: { action: "open_panel" } }] };
  return { text: s.filled > 0 ? `Filled ${s.filled}` : "Form read · nothing to fill", buttons: [{ text: "Suggest", intent: { action: "suggest" } }] };
}

function button(b: Btn, act: (b: Btn) => void): HTMLButtonElement {
  const e = document.createElement("button");
  e.type = "button";
  e.textContent = b.text;
  if (b.kind) e.className = `jc-${b.kind}`;
  e.addEventListener("pointerdown", (ev) => ev.stopPropagation());   // a press on a button is not a drag
  e.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); act(b); });
  return e;
}

function place(el: HTMLElement, ui: UiSettings): void {
  const w = el.offsetWidth || 220, h = el.offsetHeight || 60;
  const pos = ui.launcherPos;
  const x = pos ? Math.min(Math.max(4, pos.x), innerWidth - w - 4) : innerWidth - w - 16;
  const y = pos ? Math.min(Math.max(4, pos.y), innerHeight - h - 4) : innerHeight - h - 16;
  el.style.left = `${x}px`;
  el.style.top = `${y}px`;
}

function draggable(el: HTMLElement): void {
  el.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const r = el.getBoundingClientRect();
    const dx = e.clientX - r.left, dy = e.clientY - r.top;
    let moved = false;
    el.setPointerCapture?.(e.pointerId);
    const move = (m: PointerEvent) => {
      if (!moved && Math.hypot(m.clientX - e.clientX, m.clientY - e.clientY) < 4) return;
      moved = true;
      el.classList.add("jc-dragging");
      el.style.left = `${Math.min(Math.max(4, m.clientX - dx), innerWidth - r.width - 4)}px`;
      el.style.top = `${Math.min(Math.max(4, m.clientY - dy), innerHeight - r.height - 4)}px`;
    };
    const up = () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
      el.classList.remove("jc-dragging");
      if (moved && last) last.savePos({ x: Math.round(parseFloat(el.style.left)), y: Math.round(parseFloat(el.style.top)) });
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
  });
}

function act(b: Btn): void {
  if (!last) return;
  if (b.go) { b.go(); return; }
  if (!b.intent) return;
  menuOpen = false;
  note = "";
  const r = last.send(b.intent);
  if (b.intent.action === "open_panel") {
    void Promise.resolve(r).then((v) => {
      if ((v as { ok?: boolean } | undefined)?.ok === false) { note = PANEL_HINT; draw(); }
    }, () => { note = PANEL_HINT; draw(); });
  }
  draw();
}

function draw(): void {
  if (!last) return;
  const { s, ui } = last;
  const show = window === window.top && !!s && s.enabled && ui.launcher && (s.form || s.posting);
  if (!show || !s) { box?.remove(); box = null; menuOpen = false; return; }
  if (!styled) { addStyle(CSS); styled = true; }
  if (!box) {
    box = document.createElement("div");
    box.className = "jc-launcher";
    box.setAttribute("role", "region");
    box.setAttribute("aria-label", "Job Copilot");
    draggable(box);
    overlayHost().root.append(box);
  }
  const { text, buttons } = launcherLine(s);
  const line = document.createElement("div");
  line.className = "jc-line";
  const mark = document.createElement("span");
  mark.className = "jc-mark";
  mark.textContent = "◆";
  const t = document.createElement("span");
  t.className = "jc-text";
  t.textContent = text;
  const more = button({ text: "▾", go: () => { menuOpen = !menuOpen; draw(); } }, act);
  more.classList.add("jc-more");
  more.setAttribute("aria-label", "More");
  more.setAttribute("aria-expanded", String(menuOpen));
  line.append(mark, t, more);
  const row = document.createElement("div");
  row.className = "jc-row";
  row.append(...buttons.map((b) => button(b, act)));
  const parts: HTMLElement[] = [line, row];
  if (note) { const n = document.createElement("div"); n.className = "jc-note"; n.textContent = note; parts.push(n); }
  if (menuOpen) {
    const menu = document.createElement("div");
    menu.className = "jc-menu";
    menu.setAttribute("role", "menu");
    const item = (b: Btn) => { const e = button(b, act); e.setAttribute("role", "menuitem"); return e; };
    const sub = document.createElement("div");
    sub.className = "jc-sub";
    sub.textContent = "Mode for this site";
    menu.append(item({ text: "Scan again", intent: { action: "scan" } }), item({ text: "Fill all", intent: { action: "fill_all" } }),
      item({ text: "Choose fields", intent: { action: "choose_on" } }), item({ text: "Undo last fill", intent: { action: "undo_last" } }),
      item({ text: s.paused ? "Resume on this tab" : "Pause on this tab", intent: { action: s.paused ? "unpause_tab" : "pause_tab" } }),
      sub, ...MODES.map((m) => item({ text: m.label, intent: { action: "set_mode", mode: m.mode } })),
      item({ text: "Open side panel", intent: { action: "open_panel" } }),
      item({ text: "Hide launcher", go: () => { menuOpen = false; last?.hide(); } }));
    parts.push(menu);
  }
  box.replaceChildren(...parts);
  if (!box.classList.contains("jc-dragging")) place(box, ui);
}

/** Shows (or removes) the launcher for this state; top frame only. */
export function renderLauncher(s: LauncherState | null, ui: UiSettings, send: LauncherSend,
  savePos: (p: { x: number; y: number }) => void, hide: () => void = () => {}): void {
  if (window !== window.top) return;
  last = { s, ui, send, savePos, hide };
  draw();
}

/** The UI settings changed (shown, hidden, moved elsewhere). */
export function setLauncherUi(ui: UiSettings): void {
  if (!last) return;
  last = { ...last, ui };
  draw();
}

/** What the launcher shows now (the tests' window into the closed overlay). */
export function launcherView(): { text: string; note: string; buttons: { text: string; x: number; y: number }[]; x: number; y: number } | null {
  if (!box) return null;
  const r = box.getBoundingClientRect();
  return { text: box.querySelector(".jc-text")?.textContent ?? "", note: box.querySelector(".jc-note")?.textContent ?? "",
    x: r.left, y: r.top, buttons: [...box.querySelectorAll("button")].map((b) => {
      const q = b.getBoundingClientRect();
      return { text: b.textContent ?? "", x: q.left + q.width / 2, y: q.top + q.height / 2 };
    }) };
}
