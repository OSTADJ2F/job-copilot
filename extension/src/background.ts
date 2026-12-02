import { RequestTracker, type HelperError } from "./background/requests";
import { clearState, getState, hasDigest, patchState, setState } from "./background/tabs";
import type { DigestResult, HelperResponse, PageMessage, PanelCommand, PanelPush, TabError } from "./shared/types";

const HOST = "com.jobcopilot.helper";
const tracker = new RequestTracker();
const panels = new Set<chrome.runtime.Port>();

let port: chrome.runtime.Port | null = null;
let connected = false;
let backoff = 2000;
let reconnectTimer: ReturnType<typeof setTimeout> | undefined;

// ---- panel ----------------------------------------------------------------

async function activeTabId(): Promise<number | undefined> {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  return tab?.id;
}

async function updateBadge(tabId: number | undefined): Promise<void> {
  if (tabId === undefined) return;
  const text = hasDigest(tabId) && panels.size === 0 ? "•" : "";
  await chrome.action.setBadgeText({ tabId, text }).catch(() => { /* tab closed */ });
}

async function pushToPanels(): Promise<void> {
  const tabId = await activeTabId();
  const msg: PanelPush = { state: tabId === undefined ? null : getState(tabId), connected };
  for (const p of panels) p.postMessage(msg);
  await updateBadge(tabId);
}

function setConnected(value: boolean): void {
  connected = value;
  void pushToPanels();
}

// ---- helper ---------------------------------------------------------------

function post(m: object): void {
  if (!port) throw new Error("helper_disconnected");
  port.postMessage(m);
}

function ask(type: string, payload: object): Promise<unknown> {
  return tracker.send(type, payload, post);
}

function connect(): void {
  clearTimeout(reconnectTimer);
  const p = chrome.runtime.connectNative(HOST);
  port = p;
  p.onMessage.addListener((m: HelperResponse & { event?: string }) => {
    if (m.event) {
      for (const panel of panels) panel.postMessage(m);
    } else {
      tracker.receive(m);
    }
  });
  p.onDisconnect.addListener(() => {
    void chrome.runtime.lastError;   // read it so Chrome does not log "unchecked"
    if (port === p) port = null;
    tracker.failAll("helper_disconnected");
    setConnected(false);
    reconnectTimer = setTimeout(connect, backoff);
    backoff = Math.min(backoff * 2, 30000);
  });
  ask("ping", {}).then(
    () => { backoff = 2000; setConnected(true); },
    () => { /* the disconnect handler deals with it */ },
  );
}

// ---- digest ---------------------------------------------------------------

function toTabError(e: unknown): TabError {
  const err = e as HelperError;
  const code = err.code ?? (err.message === "helper_disconnected" ? "helper_disconnected" : "internal");
  return { code, message: err.message, ...(err.reset_at ? { reset_at: err.reset_at } : {}) };
}

async function onPage(tabId: number, m: PageMessage): Promise<void> {
  const cur = getState(tabId);
  if (cur && cur.url === m.url && cur.status !== "error") return;
  setState(tabId, { url: m.url, status: "reading" });
  void pushToPanels();
  try {
    const result = (await ask("digest", {
      url: m.url, text: m.text, jsonld: m.jsonld, selected_hint: m.hint,
    })) as DigestResult;
    patchState(tabId, m.url, { status: "ready", result });
  } catch (e) {
    patchState(tabId, m.url, { status: "error", error: toTabError(e) });
  }
  void pushToPanels();
}

async function onSave(): Promise<void> {
  const tabId = await activeTabId();
  const cur = tabId === undefined ? null : getState(tabId);
  if (tabId === undefined || !cur?.result || cur.saving || cur.saved) return;
  patchState(tabId, cur.url, { saving: true });
  void pushToPanels();
  try {
    await ask("save", { key: cur.result.key });
    patchState(tabId, cur.url, { saving: false, saved: true });
  } catch (e) {
    patchState(tabId, cur.url, { saving: false, error: toTabError(e) });
  }
  void pushToPanels();
}

// ---- wiring ---------------------------------------------------------------

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => { /* older Chrome */ });

chrome.runtime.onMessage.addListener((m: PageMessage, sender) => {
  if (m?.kind === "page" && sender.tab?.id !== undefined && sender.frameId === 0) void onPage(sender.tab.id, m);
});

chrome.runtime.onConnect.addListener((p) => {
  if (p.name !== "panel") return;
  panels.add(p);
  p.onMessage.addListener((c: PanelCommand) => { if (c?.kind === "save") void onSave(); });
  p.onDisconnect.addListener(() => { panels.delete(p); void pushToPanels(); });
  void pushToPanels();
});

chrome.tabs.onActivated.addListener(() => void pushToPanels());
chrome.tabs.onRemoved.addListener((tabId) => clearState(tabId));
chrome.tabs.onUpdated.addListener((tabId, info) => {
  // A new URL means the old digest no longer describes the page; the content script sends a fresh one.
  if (info.url && getState(tabId)?.url !== info.url) {
    clearState(tabId);
    void pushToPanels();
  }
});

connect();
