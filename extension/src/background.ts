import { Covers } from "./background/cover";
import { Records } from "./background/record";
import { RequestTracker } from "./background/requests";
import { Resumes, type ResumeStatus } from "./background/resume";
import { AppSessions, toTabError } from "./background/session";
import {
  clearState, findByKey, forgetTab, getState, hasDigest, isInFlight, noteOpener, openerPostingOf, patchState, postingOf,
  postingStarted, rememberPosting, requestKey, setState, tabIdsWithState,
} from "./background/tabs";
import type {
  ContentMessage, DigestResult, FixRequest, FrameCommand, HelperResponse, ItemResult, PageMessage, PanelCommand, PanelPush,
  PlanItem, PostingRef,
} from "./shared/types";

const HOST = "com.jobcopilot.helper";
const tracker = new RequestTracker();
const panels = new Map<chrome.runtime.Port, number | undefined>();   // port -> the window it lives in
const digesting = new Map<number, Promise<PostingRef | null>>();      // tab -> its digest in flight (what it finds)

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
    const id = tab?.id;
    const msg: PanelPush = id === undefined ? { state: null, connected }
      : { state: getState(id), connected, tabId: id, app: records.decorate(id, covers.decorate(id, resumes.decorate(id, apps.view(id)))) };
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
      if (m.event === "resume_status") resumes.onStatus(m as ResumeStatus);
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

/** Digests the page; resolves with the posting it found (null: none, or the request failed). */
async function onPage(tabId: number, m: PageMessage, key: string): Promise<PostingRef | null> {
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
    if (!result.found) return null;
    const ref: PostingRef = { key: result.key, title: result.digest?.title, company: result.digest?.company };
    // The tab's posting, unless a newer digest started in the tab (a tab that went on to its Apply page keeps it).
    const now = getState(tabId);
    if (!now || now.reqKey === key) rememberPosting(tabId, m.url, ref);
    return ref;
  } catch (e) {
    patch({ status: "error", error: toTabError(e) });
    return null;
  } finally {
    void pushToPanels();
  }
}

/** Digests the page unless the same request is in flight. A posting the tab remembered from another page is
 *  forgotten at once; the digest is kept while in flight, so linking (and a tab opened now) waits for it; the
 *  tab's application links again. */
function digest(tabId: number, m: PageMessage): void {
  const key = requestKey(m.url, m.text);
  if (isInFlight(getState(tabId), key)) return;
  postingStarted(tabId, m.url);
  const run = onPage(tabId, m, key).finally(() => { if (digesting.get(tabId) === run) digesting.delete(tabId); });
  digesting.set(tabId, run);
  void apps.relink(tabId);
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

// ---- application session --------------------------------------------------

/** The posting last digested in this tab, after any digest still in flight. */
async function ownPosting(tabId: number): Promise<PostingRef | null> {
  await digesting.get(tabId);
  return postingOf(tabId);
}

/** A command to one frame of a tab: its reply, or null when the frame is gone. */
const toFrame = (tabId: number, frameId: number, cmd: FrameCommand): Promise<unknown> =>
  chrome.tabs.sendMessage(tabId, cmd, { frameId }).catch(() => null);

async function fillFrame(tabId: number, frameId: number, doc: string, items: PlanItem[]): Promise<ItemResult[] | null> {
  const r = await toFrame(tabId, frameId, { kind: "fill", doc, items });
  return Array.isArray(r) ? (r as ItemResult[]) : null;
}

const resumes = new Resumes({
  ask, send: toFrame,
  job: (tabId) => apps.job(tabId),
  frames: (tabId) => apps.frames(tabId),
  amend: (tabId, fn) => apps.amend(tabId, fn),
  changed: () => void pushToPanels(),
});

const covers = new Covers({
  ask, fill: fillFrame,
  attach: (tabId, jobId, field, doc) => resumes.attachCover(tabId, jobId, field, doc),
  job: (tabId) => apps.job(tabId),
  frames: (tabId) => apps.frames(tabId),
  changed: () => void pushToPanels(),
});

const apps = new AppSessions({
  ask, ownPosting,
  openerPosting: openerPostingOf,   // what the opener showed when this tab opened, never a later posting
  fill: fillFrame,
  changed: () => void pushToPanels(),
  autoFill: () => true,   // Task 21: per-site setting
  linked: (tabId, job) => resumes.linked(tabId, job),
  beforePlan: (tabId, job, frames) => {
    covers.onPlan(tabId, job, frames);   // the cover letter is written meanwhile, never waited for
    return resumes.beforePlan(tabId, job, frames);   // the résumé first, when ready
  },
});

/** The user's submit, and the page after it (record.ts): what was sent, and whether the application went through. */
const records = new Records({
  ask, job: (tabId) => apps.job(tabId),
  docs: (tabId) => [...(apps.frames(tabId)?.values() ?? [])].map((m) => m.doc),
  resume: (tabId) => resumes.used(tabId),
  cover: (tabId, jobId) => covers.delivery(tabId, jobId),
  pageText: async (tabId, frameId) => { const r = await toFrame(tabId, frameId, { kind: "page_text" }); return typeof r === "string" ? r : null; },
  changed: () => void pushToPanels(),
  applied: (job) => apps.forgetStart(job.key),
});

/** An Apply click on a digested posting starts the application (and tailoring) before the form loads. */
async function onApplyClicked(tabId: number): Promise<void> {
  const ref = await ownPosting(tabId);
  if (ref) await apps.start(ref.key).catch(() => { /* linking retries when the form appears */ });
}

/** The panel's answer to a question: saved, and filled into the field's frame (the active tab of the panel's window
 *  when the panel names no tab). */
async function onAnswer(p: chrome.runtime.Port, c: Extract<PanelCommand, { kind: "answer" }>): Promise<void> {
  let tabId = c.tabId;
  if (tabId === undefined) {
    const windowId = panels.get(p);
    if (windowId !== undefined) tabId = (await chrome.tabs.query({ active: true, windowId }))[0]?.id;
  }
  if (tabId === undefined) return;
  const { field_id, field_kind, question, answer, options } = c;
  await apps.answer(tabId, { field_id, field_kind, question, answer, options });
}

// ---- wiring ---------------------------------------------------------------

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => { /* older Chrome */ });

chrome.runtime.onMessage.addListener((m: ContentMessage, sender, reply) => {
  const tabId = sender.tab?.id;
  const frameId = sender.frameId ?? 0;
  if (tabId === undefined) return undefined;
  switch (m?.kind) {
    case "page":
      if (frameId === 0 && sender.tab?.url === m.url) digest(tabId, m);   // else the tab has navigated on since
      return undefined;
    case "frame":
      reply(frameId);
      return undefined;
    case "form":
      void apps.onForm(tabId, frameId, m);
      return undefined;
    case "apply_clicked":
      if (frameId === 0) void onApplyClicked(tabId);
      return undefined;
    case "field_fix": {
      const req: FixRequest = { field: m.field, html: m.html, target: m.target, attempts: m.attempts };
      apps.fieldFix(tabId, req).then(reply, () => reply([]));
      return true;   // replies later
    }
    case "file":   // a part of the résumé for a frame's upload, for the tab's own job
      resumes.file(tabId, m).then(reply, (e) => reply({ ok: false, error: String(e) }));
      return true;
    case "restored":   // fields a frame put back after a slow résumé parser
      resumes.restored(tabId, frameId, m);
      return undefined;
    case "submit":   // the user clicked submit in a frame
      records.onSubmit(tabId, frameId, m);
      return undefined;
    case "page_changed":   // a frame's page changed a lot after a submit
      records.onChanged(tabId, m.text);
      return undefined;
    default:
      return undefined;
  }
});

chrome.runtime.onConnect.addListener((p) => {
  if (p.name !== "panel") return;
  panels.set(p, undefined);
  p.onMessage.addListener((c: PanelCommand) => {
    if (c?.kind === "hello") { panels.set(p, c.windowId); void pushToPanels(); }
    else if (c?.kind === "save") void onSave(c.key);
    else if (c?.kind === "fill") void apps.fillNow(c.tabId);
    else if (c?.kind === "answer") void onAnswer(p, c);
    else if (c?.kind === "mark_applied") void records.markApplied(c.tabId, c.job_id);
    else if (c?.kind === "scroll_to") void toFrame(c.tabId, c.frame, { kind: "scroll_to", id: c.id });
    else if (c?.kind === "resume_compare") void resumes.compare(c.tabId);
    else if (c?.kind === "resume_revert") void resumes.revert(c.tabId, c.block_id);
    else if (c?.kind === "resume_retry") void resumes.retry(c.tabId);
    else if (c?.kind === "resume_original") void resumes.useOriginal(c.tabId);
    else if (c?.kind === "cover_write") void covers.write(c.tabId);
    else if (c?.kind === "cover_regenerate") void covers.regenerate(c.tabId);
    else if (c?.kind === "cover_save" && typeof c.text === "string") void covers.save(c.tabId, c.text);
  });
  p.onDisconnect.addListener(() => { panels.delete(p); void pushToPanels(); });
});

chrome.tabs.onActivated.addListener(() => void pushToPanels());
chrome.windows.onFocusChanged.addListener(() => void pushToPanels());
chrome.tabs.onCreated.addListener((tab) => {
  // the opener's posting now: its digest in flight, else what it remembers
  const opener = tab.openerTabId;
  if (tab.id !== undefined && opener !== undefined) noteOpener(tab.id, digesting.get(opener) ?? Promise.resolve(postingOf(opener)));
});
chrome.tabs.onRemoved.addListener((tabId) => {
  clearState(tabId);
  forgetTab(tabId);
  records.remove(tabId);   // first: it still needs the résumé and cover letter state of the tab
  apps.remove(tabId);
  resumes.remove(tabId);
  covers.remove(tabId);
  digesting.delete(tabId);
});
chrome.tabs.onUpdated.addListener((tabId, info) => {
  // A new URL means the old digest no longer describes the page; the content script sends a fresh one.
  if (info.url && getState(tabId)?.url !== info.url) {
    clearState(tabId);
    void chrome.action.setBadgeText({ tabId, text: "" }).catch(() => {});
    void pushToPanels();
  }
});
// A frame that loads a new document drops its fields from the tab's application (the top frame: all of them).
chrome.webNavigation.onCommitted.addListener(({ tabId, frameId, url, transitionType, transitionQualifiers }) => {
  apps.dropFrames(tabId, frameId, url);
  records.onCommitted(tabId, frameId, transitionType, transitionQualifiers);
});

connect();
