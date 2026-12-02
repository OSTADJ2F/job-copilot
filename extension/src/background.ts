import { RequestTracker, type HelperError } from "./background/requests";
import {
  clearState, findByKey, getState, hasDigest, isInFlight, patchState, requestKey, setState, tabIdsWithState,
} from "./background/tabs";
import type { DigestResult, HelperResponse, PageMessage, PanelCommand, PanelPush, TabError } from "./shared/types";

const HOST = "com.jobcopilot.helper";
const tracker = new RequestTracker();
const panels = new Map<chrome.runtime.Port, number | undefined>();   // port -> the window it lives in

let port: chrome.runtime.Port | null = null;
let connected = false;
let backoff = 2000;
let reconnectTimer: ReturnType<typeof setTimeout> | undefined;

// ---- panel ----------------------------------------------------------------

/** A tab gets the badge when it has a digest and its own window has no panel open. */
async function updateBadges(): Promise<void> {
  const open = new Set(panels.values());
  const ids = new Set(tabIdsWithState());
  for (const tab of await chrome.tabs.query({})) {
    if (tab.id === undefined || !ids.has(tab.id)) continue;
    const text = hasDigest(tab.id) && !open.has(tab.windowId) ? "•" : "";
    await chrome.action.setBadgeText({ tabId: tab.id, text }).catch(() => { /* tab closed */ });
  }
}

/** Each panel gets the state of the active tab in its own window. */
async function pushToPanels(): Promise<void> {
  for (const [p, windowId] of panels) {
    if (windowId === undefined) continue;   // has not said hello yet
    const [tab] = await chrome.tabs.query({ active: true, windowId });
    const msg: PanelPush = { state: tab?.id === undefined ? null : getState(tab.id), connected };
    try { p.postMessage(msg); } catch { /* panel closed */ }
  }
  await updateBadges();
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
      for (const panel of panels.keys()) panel.postMessage(m);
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
  const key = requestKey(m.url, m.text);
  if (isInFlight(getState(tabId), key)) return;
  setState(tabId, { url: m.url, status: "reading", reqKey: key });
  void pushToPanels();
  // Only the latest request for the tab may write its outcome.
  const patch = (p: Parameters<typeof patchState>[2]) => {
    if (getState(tabId)?.reqKey === key) patchState(tabId, m.url, p);
  };
  try {
    const result = (await ask("digest", {
      url: m.url, text: m.text, jsonld: m.jsonld, selected_hint: m.hint,
    })) as DigestResult;
    patch({ status: "ready", result });
  } catch (e) {
    patch({ status: "error", error: toTabError(e) });
  }
  void pushToPanels();
}

async function onSave(key: string): Promise<void> {
  const found = findByKey(key);
  if (!found) return;
  const [tabId, cur] = found;
  if (cur.saving || cur.saved) return;
  patchState(tabId, cur.url, { saving: true });
  void pushToPanels();
  try {
    await ask("save", { key });
    patchState(tabId, cur.url, { saving: false, saved: true });
  } catch (e) {
    patchState(tabId, cur.url, { saving: false, error: toTabError(e) });
  }
  void pushToPanels();
}

// ---- wiring ---------------------------------------------------------------

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => { /* older Chrome */ });

chrome.runtime.onMessage.addListener((m: PageMessage, sender) => {
  if (m?.kind !== "page" || sender.tab?.id === undefined || sender.frameId !== 0) return;
  if (sender.tab.url !== m.url) return;   // the tab has navigated on since this was read
  void onPage(sender.tab.id, m);
});

chrome.runtime.onConnect.addListener((p) => {
  if (p.name !== "panel") return;
  panels.set(p, undefined);
  p.onMessage.addListener((c: PanelCommand) => {
    if (c?.kind === "hello") { panels.set(p, c.windowId); void pushToPanels(); }
    else if (c?.kind === "save") void onSave(c.key);
  });
  p.onDisconnect.addListener(() => { panels.delete(p); void pushToPanels(); });
});

chrome.tabs.onActivated.addListener(() => void pushToPanels());
chrome.windows.onFocusChanged.addListener(() => void pushToPanels());
chrome.tabs.onRemoved.addListener((tabId) => clearState(tabId));
chrome.tabs.onUpdated.addListener((tabId, info) => {
  // A new URL means the old digest no longer describes the page; the content script sends a fresh one.
  if (info.url && getState(tabId)?.url !== info.url) {
    clearState(tabId);
    void chrome.action.setBadgeText({ tabId, text: "" }).catch(() => {});
    void pushToPanels();
  }
});

connect();
