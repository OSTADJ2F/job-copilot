/*
 * Where an on-page control goes, and whether it shows (spec §6.1): one requestAnimationFrame loop for every anchored
 * control, running only while any exist. Each frame an anchor's box is measured; `place` is called only when it changed.
 * A control is visible when its field is in the viewport, has a size, and is what the page shows at that spot (the field,
 * something inside it, or our own overlay) — a dialog or sticky header over the field hides it.
 */
import type { FieldKind } from "../../shared/types";
import { isOurs } from "./host";

export interface Box { x: number; y: number; visible: boolean }
export interface Anchor { el: HTMLElement; side: "inside" | "outside"; kind?: FieldKind; place(box: Box): void }

/** The badge's size (px) and its gap from the field's edge. */
export const BADGE = 18;
const GAP = 6;
/** Right padding wider than this holds a trailing icon of the site's (a calendar, a clear button): the badge goes left of it. */
const ICON_PAD = 24;

const GROUPS: FieldKind[] = ["radio", "checkbox_group"];
const TALL: FieldKind[] = ["textarea", "contenteditable"];

/** The centre of the badge for a field. Inside: at the right edge, left of any trailing icon; outside: just past the
 *  right edge. A group, a text area or a rich text box: its top-right corner. */
export function badgePoint(el: HTMLElement, side: "inside" | "outside", kind: FieldKind): { x: number; y: number } {
  const r = el.getBoundingClientRect();
  const top = GROUPS.includes(kind) || TALL.includes(kind) || r.height > 3 * BADGE;
  const y = top ? r.top + GAP + BADGE / 2 : r.top + r.height / 2;
  if (side === "outside") return { x: r.right + GAP + BADGE / 2, y };
  const pad = parseFloat(el.ownerDocument.defaultView?.getComputedStyle(el).paddingRight ?? "0") || 0;
  return { x: r.right - GAP - BADGE / 2 - (pad > ICON_PAD ? pad : 0), y };
}

/** What the page shows at a point of the field's own document (inside a shadow root, that root's answer). */
function shownAt(el: HTMLElement, x: number, y: number): Element | null {
  const root = el.getRootNode() as Document | ShadowRoot;
  return (root.elementFromPoint ? root.elementFromPoint(x, y) : el.ownerDocument.elementFromPoint(x, y));
}

function measure(a: Anchor): Box {
  const el = a.el;
  const kind = a.kind ?? "text";
  const p = badgePoint(el, a.side, kind);
  const r = el.getBoundingClientRect();
  const view = el.ownerDocument.defaultView;
  const w = view?.innerWidth ?? 0, h = view?.innerHeight ?? 0;
  let visible = el.isConnected && r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0 && r.top < h && r.left < w;
  if (visible) {
    // probed inside the field (the outside point lies beside it, over whatever the site has there)
    const probe = a.side === "inside" ? p : badgePoint(el, "inside", kind);
    const px = Math.min(Math.max(probe.x, r.left + 1), r.right - 1), py = Math.min(Math.max(probe.y, r.top + 1), r.bottom - 1);
    if (px < 0 || py < 0 || px >= w || py >= h) visible = false;
    else {
      const hit = shownAt(el, px, py);
      visible = !!hit && (hit === el || el.contains(hit) || isOurs(hit));
    }
  }
  return { x: Math.round(p.x * 10) / 10, y: Math.round(p.y * 10) / 10, visible };
}

const anchors = new Map<Anchor, string>();
let raf = 0;

function tick(): void {
  raf = 0;
  for (const [a, last] of anchors) {
    const box = measure(a);
    const key = `${box.x},${box.y},${box.visible}`;
    if (key === last) continue;
    anchors.set(a, key);
    try { a.place(box); } catch { /* one control's failure leaves the others placed */ }
  }
  if (anchors.size) raf = requestAnimationFrame(tick);
}

/** Places a control by its field every frame until the returned stop is called. */
export function track(a: Anchor): () => void {
  anchors.set(a, "");
  if (!raf) raf = requestAnimationFrame(tick);
  return () => {
    anchors.delete(a);
    if (!anchors.size && raf) { cancelAnimationFrame(raf); raf = 0; }
  };
}

/** Whether the loop is running (it runs only while any control is anchored). */
export const loopRunning = (): boolean => raf !== 0;
