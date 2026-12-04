/** The panel gallery: gallery.html?state=<name> runs the real panel (panel.js) against a fake `chrome` whose port
 *  replays STATES[name] after the panel's hello, and records everything the panel posts in window.__sent.
 *  window.__push(m) delivers another push. ?kit=1 also renders the component kit into #kit. */
import type { PanelPush } from "../shared/types";
import { mountKit } from "./kit";

export const STATES: Record<string, PanelPush> = {
  empty: { state: null, connected: true },
  disconnected: { state: null, connected: false },
};

declare global { interface Window { __sent: unknown[]; __push: (m: unknown) => void } }

type Listener = (m: unknown) => void;
const listeners: Listener[] = [];
const params = new URLSearchParams(location.search);
window.__sent = [];
window.__push = (m) => { for (const l of [...listeners]) l(m); };

const port = {
  name: "panel",
  postMessage(m: { kind?: string }) {
    window.__sent.push(m);
    const state = STATES[params.get("state") ?? "empty"];
    if (m.kind === "hello" && state) setTimeout(() => window.__push(structuredClone(state)), 0);
  },
  disconnect() {},
  onMessage: { addListener: (l: Listener) => { listeners.push(l); }, removeListener: () => {} },
  onDisconnect: { addListener: () => {}, removeListener: () => {} },
};
(globalThis as unknown as { chrome: unknown }).chrome = {
  runtime: { connect: () => port, id: "gallery" },
  windows: { getCurrent: async () => ({ id: 1 }) },
};

if (params.get("kit") === "1") {
  addEventListener("DOMContentLoaded", () => {
    const kit = document.getElementById("kit");
    if (kit) mountKit(kit);
  });
}
