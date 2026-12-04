/*
 * The overlay host (spec §6, G8): one element per document, appended to <html> after the site's own content, holding a
 * closed shadow root. It is fixed over the viewport and lets every click through (pointer-events: none); only the
 * controls placed in it take clicks. Nothing of the site's layout or form is touched, and the site's CSS cannot reach in.
 */

const TAG = "jc-overlay";

/** The host's own box: fixed over the viewport, above everything, invisible to clicks; every rule important so a
 *  site's stylesheet cannot move or show it. */
const HOST_STYLE = ["position: fixed", "inset: 0", "top: 0", "left: 0", "width: 100vw", "height: 100vh", "margin: 0", "padding: 0",
  "border: 0", "background: transparent", "pointer-events: none", "z-index: 2147483647", "display: block", "overflow: visible",
  "contain: layout style", "transform: none", "opacity: 1", "visibility: visible"].map((r) => `${r} !important`).join("; ");

/** The styles inside the shadow root: a reset; the controls add their own with addStyle. */
const BASE_CSS = `:host { all: initial; }
* { box-sizing: border-box; }
.jc-layer { position: absolute; inset: 0; pointer-events: none; }`;

export interface OverlayHost { root: ShadowRoot; host: HTMLElement; destroy(): void }

const hosts = new WeakMap<Document, OverlayHost>();
const ours = new WeakSet<Node>();

function sheet(doc: Document, css: string): CSSStyleSheet {
  const Sheet = (doc.defaultView as (Window & typeof globalThis) | null)?.CSSStyleSheet ?? CSSStyleSheet;
  const s = new Sheet();
  s.replaceSync(css);
  return s;
}

/** The document's overlay, made the first time it is asked for (and again if the site removed it). */
export function overlayHost(doc: Document = document): OverlayHost {
  const had = hosts.get(doc);
  if (had && had.host.isConnected) return had;
  had?.destroy();
  const host = doc.createElement(TAG);
  host.setAttribute("style", HOST_STYLE);
  host.setAttribute("aria-hidden", "false");
  const root = host.attachShadow({ mode: "closed" });
  root.adoptedStyleSheets = [sheet(doc, BASE_CSS)];
  ours.add(host);
  (doc.documentElement ?? doc).appendChild(host);
  const made: OverlayHost = {
    root, host,
    destroy() { host.remove(); if (hosts.get(doc) === made) hosts.delete(doc); },
  };
  hosts.set(doc, made);
  return made;
}

/** Adds a stylesheet to the document's overlay (each control's own rules). */
export function addStyle(css: string, doc: Document = document): void {
  const { root } = overlayHost(doc);
  root.adoptedStyleSheets = [...root.adoptedStyleSheets, sheet(doc, css)];
}

/** Whether a node is the overlay's host or inside its shadow root. */
export function isOurs(n: Node): boolean {
  if (ours.has(n)) return true;
  const root = n.getRootNode?.();
  return root instanceof ShadowRoot && ours.has(root.host);
}
