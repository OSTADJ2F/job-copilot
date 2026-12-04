/** The panel gallery: gallery.html?state=<name> runs the real panel (panel.js) against a fake `chrome` whose port
 *  replays STATES[name] after the panel's hello, and records everything the panel posts in window.__sent.
 *  window.__push(m) delivers another push. ?kit=1 also renders the component kit into #kit. */
import { DEFAULTS, withPreset } from "../shared/settings";
import type { AppView, DocKind, DocView, DocsView, PanelPush } from "../shared/types";
import { mountKit } from "./kit";

const HOST = "jobs.acme.test";
const MANUAL = withPreset(DEFAULTS.defaults, "manual");
const LINKED: AppView = { status: "idle", job: { job_id: 3, key: "k3", title: "Backend Engineer", company: "Acme", status: "saved" },
  amber: [], red: [], questions: [] };
const linkedManual: PanelPush = { state: null, connected: true, tabId: 7, host: HOST, behaviour: MANUAL, paused: false, app: LINKED };

const UP = "C:/Users/sam/JOB/data/upload";
const ready = (name: string, dir: string, version: string, note?: string): DocView =>
  ({ state: "ready", name, path: `${UP}/${dir}/${name}`, version, bytes: 1234, ...(note ? { note } : {}) });
const BASE = ready("Sam Rivera - Resume.pdf", "Base", "100-1234");
const TAILORED = ready("Sam Rivera - Resume.pdf", "Acme - Backend Engineer", "200-1234", "3 changes");
const COVER = ready("Sam Rivera - Cover Letter.pdf", "Acme - Backend Engineer", "300-1234", "212 words");
const JOB = { jobId: 3, title: "Backend Engineer", company: "Acme", own: true, folder: UP };
const docs = (d: Partial<DocsView>): DocsView => ({ ...JOB, base: BASE, tailored: { state: "none" }, cover: { state: "none" }, ...d });

export const STATES: Record<string, PanelPush> = {
  empty: { state: null, connected: true },
  disconnected: { state: null, connected: false, tabId: 7, host: HOST, behaviour: MANUAL },
  linked_manual: linkedManual,
  paused: { ...linkedManual, paused: true },
  site_off: { state: null, connected: true, tabId: 7, host: HOST, behaviour: withPreset(DEFAULTS.defaults, "off") },
  matched: { state: null, connected: true, tabId: 7, host: HOST, behaviour: MANUAL,
    form: { found: true, fields: 12, fresh: 12, scanned: false, entries: [], match: { key: "k9", title: "Data Engineer", company: "Acme" } } },
  docs_all_ready: { ...linkedManual, docs: docs({ tailored: TAILORED, cover: COVER }) },
  docs_base_only: { ...linkedManual, docs: docs({}) },
  docs_tailoring: { ...linkedManual, docs: docs({ tailored: { state: "running" } }) },
  docs_failed: { ...linkedManual, docs: docs({ tailored: { state: "failed", error: "Claude's usage limit was reached" },
    cover: { state: "failed", error: "couldn't make the cover letter PDF: Word: timed out" } }) },
  docs_no_job: { state: null, connected: true, tabId: 7, host: HOST, behaviour: MANUAL,
    docs: { folder: UP, base: BASE, tailored: { state: "none" }, cover: { state: "none" } } },
};

/** A 1234-byte PDF (its header, then filler) as base64: what the fake port sends for every doc_file. */
const PDF_B64 = btoa(`%PDF-1.4${String.fromCharCode(10)}${"x".repeat(1234 - 9)}`);

declare global { interface Window { __sent: unknown[]; __push: (m: unknown) => void; __states: Record<string, PanelPush> } }

type Listener = (m: unknown) => void;
const listeners: Listener[] = [];
const params = new URLSearchParams(location.search);
window.__sent = [];
window.__states = STATES;
let last: PanelPush | undefined;
window.__push = (m) => {
  if (m && typeof m === "object" && "connected" in m) last = m as PanelPush;
  for (const l of [...listeners]) l(m);
};

const port = {
  name: "panel",
  postMessage(m: { kind?: string; rid?: number; which?: DocKind; format?: string }) {
    window.__sent.push(m);
    const state = STATES[params.get("state") ?? "empty"];
    if (m.kind === "hello" && state) setTimeout(() => window.__push(structuredClone(state)), 0);
    if (m.kind === "docs_load" && last) { const again = last; setTimeout(() => window.__push(structuredClone(again)), 0); }
    if (m.kind === "doc_file" && m.which) {
      const doc = last?.docs?.[m.which];
      const docx = m.format === "docx";
      const result = { name: (doc?.name ?? "file.pdf").replace(/\.pdf$/, docx ? ".docx" : ".pdf"),
        mime: docx ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document" : "application/pdf",
        part: 0, parts: 1, version: doc?.version ?? "0-0", b64: PDF_B64 };
      setTimeout(() => window.__push({ kind: "reply", rid: m.rid, ok: true, result }), 0);
    }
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
