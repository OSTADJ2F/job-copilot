/*
 * A field's popover (spec §6.1): what the badge means, with the actions that fit its state, and a ⋯ menu. Opened by
 * hovering or clicking a badge, or by Alt+J in the field; Escape closes it and puts the focus back in the field.
 * Every text (a value, a reason, a question) goes in through textContent: page and Claude text is never markup.
 */
import type { BadgeState, DocKind, IntentMessage } from "../../shared/types";
import { addStyle, overlayHost } from "./host";
import { BADGE, badgePoint } from "./position";

export type Intent = Omit<IntentMessage, "kind" | "doc">;

const DOC_NAMES: Record<DocKind, string> = { base: "Base résumé", tailored: "Tailored résumé", cover: "Cover letter" };
const SOURCES: Record<string, string> = { profile: "Your profile", answers: "Your saved answers", resume: "Your résumé",
  inferred: "Inferred", drafted: "Drafted by Claude" };

const CSS = `.jc-pop { position: fixed; pointer-events: auto; max-width: 300px; min-width: 200px; background: #fff; color: #1f2328;
  border: 1px solid #d0d7de; border-radius: 8px; box-shadow: 0 6px 24px rgba(0,0,0,.18); padding: 10px 12px;
  font: 13px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; z-index: 1; }
.jc-pop p { margin: 0 0 6px; overflow-wrap: anywhere; }
.jc-pop .jc-muted { color: #57606a; }
.jc-pop .jc-err { color: #b42318; }
.jc-pop .jc-value { font-weight: 600; white-space: pre-wrap; }
.jc-pop .jc-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.jc-pop button { font: inherit; border: 1px solid #d0d7de; border-radius: 6px; background: #f6f8fa; color: #1f2328;
  padding: 3px 10px; cursor: pointer; }
.jc-pop button.jc-primary { background: #0969da; border-color: #0969da; color: #fff; }
.jc-pop button:focus-visible { outline: 2px solid #0969da; outline-offset: 2px; }
.jc-pop .jc-menu { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; border-top: 1px solid #d0d7de; padding-top: 8px; }
.jc-pop .jc-menu button { text-align: left; background: transparent; border-color: transparent; }
@media (prefers-color-scheme: dark) {
  .jc-pop { background: #161b22; color: #e6edf3; border-color: #30363d; }
  .jc-pop .jc-muted { color: #8d96a0; } .jc-pop .jc-err { color: #ff7b72; }
  .jc-pop button { background: #21262d; color: #e6edf3; border-color: #30363d; }
  .jc-pop .jc-menu { border-color: #30363d; }
}`;

let styled = false;
let open: { id: string; box: HTMLElement; field: HTMLElement | null } | null = null;

export interface PopoverCtx {
  state: BadgeState | null;        // null: a field no scan has tagged yet
  field: HTMLElement | null;
  docs: DocKind[];
  /** Sends an intent for this field (tagging it first when it has no ID yet). */
  act: (i: Omit<Intent, "id">) => void;
  focusField: () => void;
}

const clip = (s: string, n = 120): string => (s.length > n ? `${s.slice(0, n - 1)}…` : s);
export function valueText(v: BadgeState["value"]): string {
  if (v === undefined) return "";
  if (typeof v === "boolean") return v ? "Yes (ticked)" : "No (unticked)";
  return clip(Array.isArray(v) ? v.join(", ") : v);
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function button(text: string, go: () => void, primary = false): HTMLButtonElement {
  const b = el("button", primary ? "jc-primary" : "", text);
  b.type = "button";
  b.addEventListener("click", (e) => { e.stopPropagation(); go(); });
  return b;
}

/** The lines and buttons for a state (spec §6.1's table). */
function body(c: PopoverCtx, close: () => void): HTMLElement[] {
  const s = c.state;
  const out: HTMLElement[] = [];
  const row = el("div", "jc-row");
  const act = (i: Omit<Intent, "id">) => () => { c.act(i); close(); };
  const line = (text: string, cls = "") => out.push(el("p", cls, text));
  if (s) out.push(el("p", "jc-muted", s.label));
  if (s?.kind === "file") {
    line("Attach to this field:");
    for (const d of (c.docs.length ? c.docs : (["base", "tailored", "cover"] as DocKind[]))) {
      row.append(button(DOC_NAMES[d], act({ action: "fill", which: d }), d !== "cover"));
    }
  } else if (!s || s.state === "idle") {
    line("Fill this field");
    row.append(button("Fill", act({ action: "fill" }), true));
  } else {
    switch (s.state) {
      case "working":
        line("Asking Claude…");
        row.append(button("Cancel", act({ action: "stop" })));
        break;
      case "ready":
        line(valueText(s.value), "jc-value");
        if (s.source) line(SOURCES[s.source] ?? s.source, "jc-muted");
        if (s.reason) line(s.reason, "jc-muted");
        row.append(button("Fill", act({ action: "fill" }), true),
          button("Edit", () => { c.act({ action: "fill" }); close(); c.focusField(); }),
          button("Skip", act({ action: "skip" })));
        break;
      case "filled": case "inferred":
        if (s.source) line(SOURCES[s.source] ?? s.source, "jc-muted");
        if (s.state === "inferred" && s.reason) line(s.reason, "jc-muted");
        row.append(button("Undo", act({ action: "undo" })));
        row.append(s.state === "filled" ? button("Refill", act({ action: "fill" }))
          : button("Edit", () => { close(); c.focusField(); }));
        break;
      case "ask":
        line(s.question ?? s.label, "jc-value");
        line("Type your answer in the field — it is saved for next time.", "jc-muted");
        row.append(button("Go to the field", () => { close(); c.focusField(); }, true));
        break;
      case "failed":
        line(s.error ? `Didn't stick: ${s.error}` : "Didn't stick", "jc-err");
        row.append(button("Retry", act({ action: "fill" }), true));
        break;
      case "skipped":
        line("Skipped");
        row.append(button("Include", act({ action: "include" }), true),
          button("Never fill this question", act({ action: "never" })));
        break;
      case "yours":
        line("Your value — kept");
        row.append(button("Replace with suggestion", act({ action: "fill" })));
        break;
      case "left":
        line(s.leftWhy ? `Left as it was: ${s.leftWhy}` : "Left as it was", "jc-muted");
        break;
    }
  }
  if (row.childElementCount) out.push(row);
  if (s) {
    const menu = el("div", "jc-menu");
    menu.setAttribute("role", "group");
    menu.setAttribute("aria-label", "More");
    menu.append(button("Skip this time", act({ action: "skip" })),
      button("Never fill this question on this site", act({ action: "never", site: true })),
      button("Never fill this question anywhere", act({ action: "never" })),
      button("Always ask me", act({ action: "ask_always" })));
    out.push(menu);
  }
  return out;
}

/** Opens the popover of a field by its badge's place; focus goes into it when `focus`. */
export function showPopover(id: string, c: PopoverCtx, focus = false): void {
  closePopover(false);
  const { root } = overlayHost();
  if (!styled) { addStyle(CSS); styled = true; }
  const box = el("div", "jc-pop");
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-label", `Job Copilot: ${c.state?.label ?? "this field"}`);
  box.dataset.id = id;
  const close = () => closePopover(true);
  box.append(...body(c, close));
  box.addEventListener("keydown", (e) => {
    const buttons = [...box.querySelectorAll("button")];
    const i = buttons.indexOf(root.activeElement as HTMLButtonElement);
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === "ArrowDown" || e.key === "ArrowRight") { e.preventDefault(); buttons[(i + 1) % buttons.length]?.focus(); }
    else if (e.key === "ArrowUp" || e.key === "ArrowLeft") { e.preventDefault(); buttons[(i - 1 + buttons.length) % buttons.length]?.focus(); }
  });
  root.append(box);
  open = { id, box, field: c.field };
  if (c.field) {
    const p = badgePoint(c.field, "inside", c.state?.kind ?? "text");
    const r = c.field.getBoundingClientRect();
    const below = r.bottom + 6;
    const h = box.offsetHeight, w = box.offsetWidth;
    const top = below + h > innerHeight && r.top - 6 - h > 0 ? r.top - 6 - h : below;
    box.style.top = `${Math.max(4, top)}px`;
    box.style.left = `${Math.max(4, Math.min(innerWidth - w - 4, p.x + BADGE / 2 - w))}px`;
  }
  if (focus) box.querySelector("button")?.focus();
}

/** Closes the open popover; `refocus` puts the focus back in its field. */
export function closePopover(refocus = false): void {
  if (!open) return;
  const { box, field } = open;
  open = null;
  box.remove();
  if (refocus) field?.focus({ preventScroll: true });
}

export const popoverOpen = (): string | null => open?.id ?? null;
export const popoverBox = (): HTMLElement | null => open?.box ?? null;
