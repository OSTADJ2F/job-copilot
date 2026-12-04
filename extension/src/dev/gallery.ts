/** The panel gallery: gallery.html?state=<name> runs the real panel (panel.js) against a fake `chrome` whose port
 *  replays STATES[name] after the panel's hello, and records everything the panel posts in window.__sent.
 *  window.__push(m) delivers another push. ?kit=1 also renders the component kit into #kit. */
import { DEFAULTS, withPreset } from "../shared/settings";
import type { AppView, PanelPush } from "../shared/types";
import { mountKit } from "./kit";

const HOST = "jobs.acme.test";
const MANUAL = withPreset(DEFAULTS.defaults, "manual");
const LINKED: AppView = { status: "idle", job: { job_id: 3, key: "k3", title: "Backend Engineer", company: "Acme", status: "saved" },
  amber: [], red: [], questions: [] };
const linkedManual: PanelPush = { state: null, connected: true, tabId: 7, host: HOST, behaviour: MANUAL, paused: false, app: LINKED };

export const STATES: Record<string, PanelPush> = {
  empty: { state: null, connected: true },
  disconnected: { state: null, connected: false, tabId: 7, host: HOST, behaviour: MANUAL },
  linked_manual: linkedManual,
  paused: { ...linkedManual, paused: true },
  site_off: { state: null, connected: true, tabId: 7, host: HOST, behaviour: withPreset(DEFAULTS.defaults, "off") },
  matched: { state: null, connected: true, tabId: 7, host: HOST, behaviour: MANUAL,
    form: { found: true, fields: 12, fresh: 12, scanned: false, entries: [], match: { key: "k9", title: "Data Engineer", company: "Acme" } } },
};

declare global { interface Window { __sent: unknown[]; __push: (m: unknown) => void; __states: Record<string, PanelPush> } }

type Listener = (m: unknown) => void;
const listeners: Listener[] = [];
const params = new URLSearchParams(location.search);
window.__sent = [];
window.__states = STATES;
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
