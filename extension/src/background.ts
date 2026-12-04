import { Activity } from "./background/activity";
import { coverFieldsOf, Covers } from "./background/cover";
import { Documents } from "./background/documents";
import { Pause, type PauseStore } from "./background/pause";
import { Records } from "./background/record";
import { RequestTracker } from "./background/requests";
import { resumeFieldOf, Resumes, type ResumeStatus } from "./background/resume";
import { areaFlagStore, Ledger } from "./background/ledger";
import { Linking } from "./background/linking";
import { Marks } from "./background/marks";
import { wireCommands } from "./background/commands";
import { Orchestrator } from "./background/orchestrator";
import { chromeLocal, chromeSession, SettingsStore } from "./background/settings";
import { fieldRule } from "./shared/settings";
import { hostOf, toTabError, unionFields } from "./background/util";
import {
  clearState, findByKey, forgetTab, getState, hasDigest, isInFlight, noteApplyClick, noteOpener, openerPostingOf, patchState,
  postingOf, postingStarted, rememberPosting, requestKey, setState, tabIdsWithState, topCommitted,
} from "./background/tabs";
import {
  isClaudeModel, type ClaudeModel, type ContentMessage, type DigestResult, type FixRequest, type FrameCommand, type HelperResponse,
  type DocKind, type DocsView, type ItemResult, type PageMessage, type PanelCommand, type PanelPush, type PanelReply, type PlanItem, type PostingRef,
  type FieldEntry, type UserCommand,
} from "./shared/types";

const HOST = "com.jobcopilot.helper";
/** The pause after a usage limit, kept in chrome.storage.session so a restarted worker has it too. */
const pauseStore: PauseStore = {
  get: async () => (await chrome.storage.session.get("pausedUntil")).pausedUntil as number | undefined,
  set: async (until) => { await (until === null ? chrome.storage.session.remove("pausedUntil") : chrome.storage.session.set({ pausedUntil: until })); },
};
const pause = new Pause(pauseStore, () => { void pushToPanels(); if (pause.until() === null) void replaySkipped(); });
const pauseLoaded = pause.load();   // a restarted worker's kept pause, waited for before any automatic read
const tracker = new RequestTracker((e) => { if (e.code === "usage_limit") pause.note(e.reset_at); });
const panels = new Map<chrome.runtime.Port, number | undefined>();   // port -> the window it lives in
const digesting = new Map<number, Promise<PostingRef | null>>();      // tab -> its digest in flight (what it finds)
const hosts = new Map<number, string>();                              // tab -> the host its top frame shows
const skipped = new Map<number, PageMessage>();                       // tab -> the posting it shows, not read (off or paused)

let port: chrome.runtime.Port | null = null;
let connected = false;
let model: ClaudeModel | undefined;   // the helper's model setting, once it has said
let helperVersion: string | undefined;   // from its ping
let backoff = 2000;
let reconnectTimer: ReturnType<typeof setTimeout> | undefined;

// ---- panel ----------------------------------------------------------------

/** The host the tab's top frame shows now (kept for its per-site settings); empty for a page without one. */
function noteHost(tabId: number, url: string | undefined): string {
  const host = hostOf(url);
  if (url !== undefined) hosts.set(tabId, host);
  return hosts.get(tabId) ?? "";
}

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

/** What the pages show: each frame's badges and the top frame's launcher, after every change (sent a turn later, so
 *  everything it reads exists by then). */
const marks = new Marks({
  entries: (tabId) => orch.form(tabId)?.entries ?? [],
  choosing: (tabId) => orch.choosing(tabId),
  docs: (tabId) => new Map([...(ledger.frames(tabId) ?? new Map()).entries()].map(([f, m]) => [f, m.doc])),
  ready: (tabId) => { const d = docsFor(tabId); return (["base", "tailored", "cover"] as DocKind[]).filter((k) => d[k]?.state === "ready"); },
  send: (tabId, frame, cmd) => toFrame(tabId, frame, cmd),
  launcher: (tabId) => {
    const host = hosts.get(tabId) ?? "";
    if (!host) return null;
    const form = orch.launcherState(tabId);
    const posting = hasDigest(tabId);
    if (!form?.form && !posting) return null;
    return { enabled: settings.behaviour(host).enabled, paused: settings.paused(tabId), posting,
      ...(form ?? { form: false, fields: 0, fresh: 0, scanned: false, ready: 0, needs: 0, filled: 0 }) };
  },
});

/** Each panel gets the state of the active tab in its own window. */
async function pushToPanels(): Promise<void> {
  // the pages' launchers and badges, a turn later (this runs during start-up too, before everything exists)
  setTimeout(() => { for (const id of new Set([...orch.tabIds(), ...tabIdsWithState()])) marks.sync(id); }, 0);
  for (const [p, windowId] of panels) {
    if (windowId === undefined) continue;   // has not said hello yet
    const [tab] = await chrome.tabs.query({ active: true, windowId });
    const id = tab?.id;
    const until = pause.until();
    let msg: PanelPush;
    if (id === undefined) {
      msg = { state: null, connected, docs: documents.view(undefined) };
    } else {
      const host = noteHost(id, tab?.url);   // empty for a page that is not a web page: no settings, no Read button
      msg = { state: getState(id), connected, tabId: id, app: records.decorate(id, covers.decorate(id, resumes.decorate(id, orch.app(id)))),
        form: orch.form(id), activity: activity.list(id), docs: docsFor(id), host, ...(host ? { behaviour: settings.behaviour(host) } : {}), paused: settings.paused(id) };
    }
    if (until !== null) msg.pausedUntil = until;
    if (connected && model) msg.model = model;
    msg.settings = settings.all();
    if (connected && helperVersion) msg.helperVersion = helperVersion;
    try { p.postMessage(msg); } catch { /* panel closed */ }
  }
  await updateBadges();
}

function setConnected(value: boolean): void {
  connected = value;
  void pushToPanels();
}

// ---- the Documents dock ----------------------------------------------------

/** The dock's view for a tab, with what the tab adds when it shows the tab's own job: which documents its form
 *  holds (attached here), and which have a file field to attach to. */
function docsFor(tabId: number): DocsView {
  const v = documents.view(tabId);
  const job = linking.job(tabId);
  if (!v.own || !job) return v;
  const fields = unionFields(ledger.frames(tabId) ?? new Map());
  const resumeField = !!resumeFieldOf(fields), coverField = coverFieldsOf(fields).some((f) => f.kind === "file");
  const used = resumes.used(tabId, job.job_id);
  return { ...v, base: { ...v.base, inForm: used === "original", attach: resumeField },
    tailored: { ...v.tailored, inForm: used === "tailored", attach: resumeField },
    cover: { ...v.cover, inForm: covers.delivery(tabId, job.job_id) === "pdf", attach: coverField } };
}

/** The dock's Attach: the document into the tab's form, for the tab's job. */
async function attachDoc(tabId: number, which: DocKind): Promise<void> {
  const job = linking.job(tabId), frames = ledger.frames(tabId);
  if (!job || !frames) return;
  let reply;
  if (which === "cover") {
    const field = coverFieldsOf(unionFields(frames)).find((f) => f.kind === "file");
    const doc = field && frames.get(field.frame)?.doc;
    if (!field || doc === undefined) return;
    // over a file only when it is the letter the extension attached here
    reply = await resumes.attachCover(tabId, job.job_id, field, doc, covers.delivery(tabId, job.job_id) === "pdf");
  } else {
    reply = await resumes.attachDoc(tabId, which === "base");
  }
  if (reply?.ok) activity.add(tabId, `Attached "${reply.name ?? which}"`, "you clicked Attach");
  void pushToPanels();
}

/** The jobs the open tabs are applying for. */
const tabJobs = (): number[] => orch.tabIds().map((id) => linking.job(id)?.job_id).filter((j): j is number => j !== undefined);

// ---- helper ---------------------------------------------------------------

function post(m: object): void {
  if (!port) throw new Error("helper_disconnected");
  port.postMessage(m);
}

function ask(type: string, payload: object): Promise<unknown> {
  return tracker.send(type, payload, post);
}

/** Reads ({get: true}) or sets the Claude model; the panels show what the helper replies. A failed read is tried
 *  again at the next connect; a failed set leaves the model as it was. */
function askModel(payload: { get: true } | { model: ClaudeModel }): void {
  ask("model", payload).then((r) => {
    const m = (r as { model?: unknown } | null)?.model;
    if (isClaudeModel(m)) model = m;
  }, () => { /* kept as it was */ }).finally(() => void pushToPanels());
}

function connect(): void {
  clearTimeout(reconnectTimer);
  const p = chrome.runtime.connectNative(HOST);
  port = p;
  p.onMessage.addListener((m: HelperResponse & { event?: string }) => {
    if (m.event) {
      const ev = m as { code?: unknown; reset_at?: unknown };
      if (ev.code === "usage_limit") pause.note(typeof ev.reset_at === "string" ? ev.reset_at : undefined);   // tailoring hit the limit
      if (m.event === "resume_status") {
        resumes.onStatus(m as ResumeStatus);
        const jobId = (m as { job_id?: unknown }).job_id;
        if (typeof jobId === "number") void documents.refresh(jobId);
      }
      if (m.event === "documents_changed") documents.refreshAll(tabJobs());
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
    (r) => { const v = (r as { version?: unknown } | null)?.version; if (typeof v === "string") helperVersion = v;
      backoff = 2000; setConnected(true); void settings.retryMigration().catch(() => {}); askModel({ get: true });
      documents.refreshAll(tabJobs()); },
    () => { /* the disconnect handler deals with it */ },
  );
}

// ---- digest ---------------------------------------------------------------

/** Digests the page; resolves with the posting it found, when it is still the tab's (null: none, the request failed,
 *  or the tab's posting epoch moved on while it was read: another digest, a posting skipped, another site). */
async function onPage(tabId: number, m: PageMessage, key: string, epoch: number): Promise<PostingRef | null> {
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
    // The tab's posting, unless it stopped counting meanwhile (a tab that followed Apply to its form keeps it).
    return rememberPosting(tabId, m.url, ref, epoch) ? ref : null;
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
  skipped.delete(tabId);
  if (isInFlight(getState(tabId), key)) return;
  const epoch = postingStarted(tabId, m.url);
  const run = onPage(tabId, m, key, epoch).finally(() => { if (digesting.get(tabId) === run) digesting.delete(tabId); });
  digesting.set(tabId, run);
  void orch.relink(tabId);
}

const readsItself = (url: string): boolean => {
  const b = settings.behaviour(hostOf(url));
  return b.enabled && b.postings === "auto" && pause.until() === null;
};

/** A posting the content script found: read it, unless the site does not read postings by itself or Claude's usage
 *  limit paused it (the panel then offers Read this posting). A posting not read still means the tab shows another
 *  one now: the posting it remembers from another page no longer counts, and its application links again (to a
 *  saved job the helper finds, else a digest of the form page, which a pause refuses: no link rather than the wrong
 *  one). It is read once reading is automatic again, if the tab still shows it (replaySkipped). */
async function autoDigest(tabId: number, m: PageMessage): Promise<void> {
  await pauseLoaded;
  await settingsReady;
  if (readsItself(m.url)) {
    digest(tabId, m);
    return;
  }
  skipped.set(tabId, m);
  postingStarted(tabId, m.url);   // a digest still in flight is not the tab's posting either: linking need not wait for it
  digesting.delete(tabId);
  void orch.relink(tabId);
}

/** Reading became automatic again (the pause ended, or the site reads postings by itself now): each tab still showing a posting it
 *  skipped, and not read since, reads it now. */
async function replaySkipped(): Promise<void> {
  await pauseLoaded;
  await settingsReady;
  for (const [tabId, m] of [...skipped]) {
    if (!readsItself(m.url)) continue;
    const tab = await chrome.tabs.get(tabId).catch(() => null);
    if (skipped.get(tabId) !== m) continue;   // read, or replaced, meanwhile
    if (tab && (tab.url === undefined || tab.url === m.url)) digest(tabId, m);
    else skipped.delete(tabId);
  }
}

/** The panel's Read this posting: the tab's top frame says what its page holds now, and it is digested as usual. */
async function readPosting(tabId: number): Promise<void> {
  const page = (await toFrame(tabId, 0, { kind: "read_page" })) as PageMessage | null;
  if (page?.kind === "page" && typeof page.url === "string" && typeof page.text === "string") {
    digest(tabId, { kind: "page", url: page.url, text: page.text, jsonld: Array.isArray(page.jsonld) ? page.jsonld : [], hint: page.hint ?? null });
    return;
  }
  const url = (await chrome.tabs.get(tabId).catch(() => null))?.url ?? "";
  setState(tabId, { url, status: "error", error: { code: "internal", message: "Couldn't read this page — reload it and try again" } });
  void pushToPanels();
}

/** A panel command that wants an answer: replies on the port with the command's `rid`. */
function answerPanel(p: chrome.runtime.Port, rid: number, work: Promise<unknown>): void {
  const send = (r: PanelReply): void => { try { p.postMessage(r); } catch { /* panel closed */ } };
  work.then((result) => send({ kind: "reply", rid, ok: true, result }),
    (e) => send({ kind: "reply", rid, ok: false, error: toTabError(e).message }));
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

/** What the extension may do by itself on this tab's site (settings.ts), the user's pause, and its field rules. */
const settings = new SettingsStore(chromeLocal, chromeSession,
  async () => ((await ask("site_settings", { get: true })) as { settings?: Record<string, { auto_digest?: boolean; auto_fill?: boolean }> } | null)?.settings ?? {});
const settingsReady = settings.ready().catch(() => { /* the defaults */ });
const behaviour = (tabId: number) => settings.behaviour(hosts.get(tabId) ?? "");
const ruleOf = (tabId: number, e: FieldEntry) => fieldRule(settings.all(), hosts.get(tabId) ?? "", e);

const ledger = new Ledger(areaFlagStore(chromeSession));
const activity = new Activity();   // what the extension did on each tab, and why

const resumes = new Resumes({
  ask, send: toFrame,
  job: (tabId) => linking.job(tabId),
  frames: (tabId) => ledger.frames(tabId),
  amend: (tabId, fn) => orch.amend(tabId, fn),
  changed: () => void pushToPanels(),
  ready: (tabId) => void orch.onEvent(tabId, { kind: "resume_ready" }),
  restoreMode: (tabId) => behaviour(tabId).restoreAfterParser,
  keepSites: (tabId, ids) => orch.setOwner(tabId, ids, "site"),
});

const covers = new Covers({
  ask, fill: fillFrame,
  attach: (tabId, jobId, field, doc) => resumes.attachCover(tabId, jobId, field, doc),
  job: (tabId) => linking.job(tabId),
  frames: (tabId) => ledger.frames(tabId),
  changed: () => void pushToPanels(),
});

/** The documents the dock shows; the last job it showed is kept for a restarted worker. */
const documents = new Documents({
  ask, job: (tabId) => linking.job(tabId), changed: () => void pushToPanels(),
  lastJob: {
    get: async () => (await chrome.storage.session.get("docsLastJob")).docsLastJob as number | undefined,
    set: async (jobId) => { await chrome.storage.session.set({ docsLastJob: jobId }); },
  },
});
/** After a cover letter request: its PDF in data/upload is made current. */
const coverDone = (tabId: number) => () => { const j = linking.job(tabId)?.job_id; if (j !== undefined) void documents.refresh(j); };

const linking = new Linking({
  ask, ownPosting,
  openerPosting: openerPostingOf,   // what the opener showed when this tab opened, never a later posting
  prepare: (tabId) => behaviour(tabId).tailor === "auto",
  changed: () => void pushToPanels(),
  linked: (tabId, job) => { resumes.linked(tabId, job); void documents.refresh(job.job_id); },
  unlinked: (tabId) => records.dropSteps(tabId),
});

const orch = new Orchestrator({
  ask, toFrame, behaviour, paused: (tabId) => settings.paused(tabId), skip: (tabId, e) => ruleOf(tabId, e) === "never", asks: (tabId, e) => ruleOf(tabId, e) === "ask", ledger, linking,
  changed: (tabId) => { void pushToPanels(); marks.sync(tabId); },
  log: (tabId, text, why) => activity.add(tabId, text, why),
  beforeSuggest: (tabId, job, frames, paused) => {
    const b = behaviour(tabId);
    if (b.coverLetter === "auto" && !paused) covers.onPlan(tabId, job, frames);   // written meanwhile, never waited for
    return resumes.beforePlan(tabId, job, frames, b.attachResume === "auto" && !paused);   // the résumé first, when ready
  },
  attachResume: (tabId) => resumes.attachNow(tabId),
  deliverCover: (tabId) => covers.write(tabId),
});
settings.onChange(() => { for (const id of orch.tabIds()) orch.onSettings(id); void pushToPanels(); void replaySkipped(); });


/** The user's submit, and the page after it (record.ts): what was sent, and whether the application went through. */
const records = new Records({
  ask, job: (tabId) => linking.job(tabId),
  docs: (tabId) => [...(ledger.frames(tabId)?.values() ?? [])].map((m) => m.doc),
  resume: (tabId, jobId) => resumes.used(tabId, jobId),
  cover: (tabId, jobId) => covers.delivery(tabId, jobId),
  pageText: async (tabId, frameId) => { const r = await toFrame(tabId, frameId, { kind: "page_text" }); return typeof r === "string" ? r : null; },
  changed: () => void pushToPanels(),
  applied: (job) => { linking.forgetStart(job.key); linking.jobStatus(job.job_id, "applied"); },   // nothing more is planned for it
  submitted: (tabId, frameId, m) => orch.submitted(tabId, frameId, m),
});

/** An Apply click on a digested posting starts the application (and tailoring) before the form loads. */
async function onApplyClicked(tabId: number): Promise<void> {
  const ref = await ownPosting(tabId);
  if (ref) await linking.startKey(ref.key, behaviour(tabId).tailor === "auto").catch(() => { /* linking retries when the form appears */ });
}

/** A command of the user's, from the panel or the page. Pausing the tab and the site's mode are settings; the rest
 *  goes to the tab's form. */
async function userCommand(tabId: number, c: UserCommand): Promise<void> {
  const host = hosts.get(tabId) ?? "";
  // a field a frame tagged just now (a right-click, a badge) that no scan has read: read it before acting on it
  if (c.frame !== undefined && c.ids?.length && c.action !== "fill" && c.ids.some((id) => !ledger.get(tabId, id))) {
    await orch.learn(tabId, c.frame, c.ids);
  }
  if (c.action === "pause_tab" || c.action === "unpause_tab") await settings.setPaused(tabId, c.action === "pause_tab");
  else if (c.action === "set_mode") { if (c.mode && host) await settings.patch({ scope: "preset", host, preset: c.mode }); }
  else if (c.action === "never" || c.action === "ask_always") {   // a rule for the field's question, from its badge
    for (const id of c.ids ?? []) {
      const e = ledger.get(tabId, id);
      if (!e) continue;
      await settings.patch({ scope: "rule", add: { sig: e.sig, label: e.field.label, action: c.action === "never" ? "never" : "ask",
        ...(c.site && host ? { site: host } : {}) } });
      if (c.action === "never") await orch.command(tabId, { action: "skip", ids: [id] });
      else orch.askAbout(tabId, [id]);
    }
  } else if (c.which && (c.action === "fill" || c.action === "attach")) await attachDoc(tabId, c.which);   // a file field's badge
  else await orch.command(tabId, c);
}

/** The field the keyboard focus is in: asked of every frame of the tab; only the focused one answers. */
async function focusedField(tabId: number): Promise<{ frame: number; id: string } | null> {
  for (const frame of orch.frameIds(tabId)) {
    const id = await toFrame(tabId, frame, { kind: "focused_field" }).catch(() => null);
    if (typeof id === "string" && id) return { frame, id };
  }
  return null;
}

wireCommands({
  command: (tabId, c) => settingsReady.then(() => userCommand(tabId, c)),
  focusedField,
  contextField: async (tabId, frame) => { const r = await toFrame(tabId, frame, { kind: "context_field" }).catch(() => null);
    return typeof r === "string" && r ? r : null; },
  stop: (tabId) => orch.stopOrResume(tabId),
  enabled: (tabId) => !!hosts.get(tabId) && behaviour(tabId).enabled && !settings.paused(tabId),
  activeTab: async () => (await chrome.tabs.query({ active: true, lastFocusedWindow: true }))[0]?.id,
});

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
  await orch.answer(tabId, { field_id, field_kind, question, answer, options });
}

// ---- wiring ---------------------------------------------------------------

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => { /* older Chrome */ });

chrome.runtime.onMessage.addListener((m: ContentMessage, sender, reply) => {
  const tabId = sender.tab?.id;
  const frameId = sender.frameId ?? 0;
  if (tabId === undefined) return undefined;
  noteHost(tabId, sender.tab?.url);   // the tab's URL, whichever frame wrote (an iframe's form follows its tab's site)
  switch (m?.kind) {
    case "page":
      if (frameId === 0 && sender.tab?.url === m.url) void autoDigest(tabId, m);   // else the tab has navigated on since
      return undefined;
    case "frame":
      reply(frameId);
      return undefined;
    case "signal":   // what a frame's form looks like now; the policy decides what follows
      void settingsReady.then(() => orch.onSignal(tabId, frameId, m));
      return undefined;
    case "activity":   // the user typed or clicked in a frame's form
      orch.onActivity(tabId, frameId, m);
      return undefined;
    case "intent": {   // the user asked for something on the page (a field's badge, the launcher)
      if (m.action === "open_panel") {   // in the click's own message (a user gesture): Chrome may still refuse
        chrome.sidePanel.open({ tabId }).then(() => reply({ ok: true }), () => reply({ ok: false }));
        return true;
      }
      const { action, id, mode, which, site } = m;
      void settingsReady.then(() => userCommand(tabId, { action, frame: frameId, ...(id ? { ids: [id] } : {}), ...(mode ? { mode } : {}),
        ...(which ? { which } : {}), ...(site ? { site } : {}) }));
      return undefined;
    }
    case "ui_patch": {   // the launcher's place, or hiding it: nothing else a page's script could reach
      const p = m.patch ?? {}, pos = p.launcherPos;
      const patch: { launcherPos?: { x: number; y: number }; launcher?: boolean } = {};
      if (pos && Number.isFinite(pos.x) && Number.isFinite(pos.y)) patch.launcherPos = { x: Math.round(pos.x), y: Math.round(pos.y) };
      if (p.launcher === false) patch.launcher = false;
      if (Object.keys(patch).length) void settings.patch({ scope: "ui", patch });
      return undefined;
    }
    case "apply_clicked":
      if (frameId === 0) {
        noteApplyClick(tabId, m.url);
        void onApplyClicked(tabId);
      }
      return undefined;
    case "field_fix": {
      const req: FixRequest = { field: m.field, html: m.html, target: m.target, attempts: m.attempts };
      orch.fieldFix(tabId, req).then(reply, () => reply([]));
      return true;   // replies later
    }
    case "file":   // a part of the résumé for a frame's upload, for the tab's own job
      resumes.file(tabId, m).then(reply, (e) => reply({ ok: false, error: String(e) }));
      return true;
    case "restored":   // fields a frame put back after a slow résumé parser
      resumes.restored(tabId, frameId, m);
      return undefined;
    case "submit":   // the user clicked submit in a frame (with a passive scan of its form)
      records.onSubmit(tabId, frameId, m);
      return undefined;
    case "step":     // the user clicked Next or Continue in a frame: what the step held, for the submit
      records.onStep(tabId, frameId, m);
      return undefined;
    case "page_changed":   // a frame's page changed a lot after a submit
      records.onChanged(tabId, m.text);
      return undefined;
    default:
      return undefined;
  }
});

/** A port from this extension's own page (the side panel), never from a content script (which has a tab). */
const ownPage = (p: chrome.runtime.Port): boolean =>
  !p.sender?.tab && p.sender?.id === chrome.runtime.id && !!p.sender?.url?.startsWith(chrome.runtime.getURL(""));

chrome.runtime.onConnect.addListener((p) => {
  if (p.name !== "panel") return;
  if (!ownPage(p)) {
    p.disconnect();
    return;
  }
  panels.set(p, undefined);
  p.onMessage.addListener((c: PanelCommand) => {
    if (c?.kind === "hello") { panels.set(p, c.windowId); void pushToPanels(); }
    else if (c?.kind === "save") void onSave(c.key);
    else if (c?.kind === "cmd") {
      const { kind: _k, tabId, ...cmd } = c;
      void userCommand(tabId, cmd);
    }
    else if (c?.kind === "settings_patch") void settings.patch(c.patch);
    else if (c?.kind === "answer") void onAnswer(p, c);
    else if (c?.kind === "mark_applied") void records.markApplied(c.tabId, c.job_id);
    else if (c?.kind === "scroll_to") void toFrame(c.tabId, c.frame, { kind: "scroll_to", id: c.id });
    else if (c?.kind === "resume_compare") void resumes.compare(c.tabId);
    else if (c?.kind === "resume_revert") void resumes.revert(c.tabId, c.block_id);
    else if (c?.kind === "resume_retry") void resumes.retry(c.tabId);
    else if (c?.kind === "resume_original") void resumes.useOriginal(c.tabId);
    else if (c?.kind === "cover_write") void covers.write(c.tabId).then(coverDone(c.tabId));
    else if (c?.kind === "cover_regenerate") void covers.regenerate(c.tabId).then(coverDone(c.tabId));
    else if (c?.kind === "cover_save" && typeof c.text === "string") void covers.save(c.tabId, c.text).then(coverDone(c.tabId));
    else if (c?.kind === "docs_load") {
      if (c.pin !== undefined) documents.pin(typeof c.pin === "number" ? c.pin : null);
      else documents.refreshAll(tabJobs());
    }
    else if (c?.kind === "doc_file") answerPanel(p, c.rid, documents.filePart(c.which, c.job_id, c.format, c.part));
    else if (c?.kind === "doc_reveal") void documents.reveal(c.which, c.job_id).catch(() => { /* the panel shows nothing */ });
    else if (c?.kind === "doc_attach") void attachDoc(c.tabId, c.which);
    else if (c?.kind === "jobs_load") answerPanel(p, c.rid, ask("jobs_list", {}));
    else if (c?.kind === "restore_mine") void resumes.restoreMine(c.tabId);
    else if (c?.kind === "keep_sites") resumes.keepSites(c.tabId);
    else if (c?.kind === "answers_load") answerPanel(p, c.rid, ask("answers_list", {}));
    else if (c?.kind === "answer_update") answerPanel(p, c.rid, ask("answer_update", { q: c.q, scope: c.scope, answer: c.answer }));
    else if (c?.kind === "answer_delete") answerPanel(p, c.rid, ask("answer_delete", { q: c.q, scope: c.scope }));
    else if (c?.kind === "job_update") {
      const { job_id, status, note } = c;
      answerPanel(p, c.rid, ask("job_update", { job_id, ...(status ? { status } : {}), ...(note ? { note } : {}) }).then((row) => {
        const key = (row as { key?: string } | null)?.key;
        if (key) linking.forgetStart(key);   // the job's status changed: a later link asks the helper again
        return row;
      }));
    }
    else if (c?.kind === "job_mark_applied") {   // My jobs' Mark applied: the helper records the application folder
      answerPanel(p, c.rid, ask("mark_applied", { job_id: c.job_id }).then((r) => {
        const status = (r as { status?: unknown } | null)?.status;
        linking.forgetStart(c.key);
        if (typeof status === "string") { linking.jobStatus(c.job_id, status); records.jobStatus(c.job_id, status); }
        return r;
      }));
    }
    else if (c?.kind === "model_set" && isClaudeModel(c.model)) askModel({ model: c.model });
    else if (c?.kind === "change_job") void orch.change(c.tabId, c.key);
    else if (c?.kind === "read_posting") void readPosting(c.tabId);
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
  orch.remove(tabId);   // its ledger and link too
  marks.remove(tabId);
  activity.remove(tabId);
  settings.forgetTab(tabId);
  resumes.remove(tabId);
  covers.remove(tabId);
  digesting.delete(tabId);
  hosts.delete(tabId);
  skipped.delete(tabId);
});
chrome.tabs.onUpdated.addListener((tabId, info) => {
  // A new URL means the old digest no longer describes the page; the content script sends a fresh one.
  if (info.url) noteHost(tabId, info.url);
  if (info.url && skipped.get(tabId)?.url !== info.url) skipped.delete(tabId);
  if (info.url && getState(tabId)?.url !== info.url) {
    clearState(tabId);
    void chrome.action.setBadgeText({ tabId, text: "" }).catch(() => {});
    void pushToPanels();
  }
});
// A frame that loads a new document drops its fields from the tab's application (the top frame: all of them). The top
// frame on another site forgets the tab's posting unless the user followed Apply (tabs.ts), and its application links again.
chrome.webNavigation.onCommitted.addListener(({ tabId, frameId, url, transitionType, transitionQualifiers }) => {
  const top = frameId === 0 ? topCommitted(tabId, url, transitionType, transitionQualifiers ?? []) : undefined;
  orch.onNavigated(tabId, frameId, url);
  if (top?.moved) records.dropSteps(tabId);
  if (top?.forgot) {
    digesting.delete(tabId);   // a digest still in flight comes back as no posting (tabs.ts epoch): no need to wait for it
    void orch.relink(tabId);
  }
  records.onCommitted(tabId, frameId, transitionType, transitionQualifiers);
});

connect();
// A worker that starts again (Chrome stops an idle one) knows nothing of the pages open: each tab's frames say again
// what their forms look like, and drop the badges and launcher the last worker drew.
void chrome.tabs.query({}).then((tabs) => {
  for (const tab of tabs) if (tab.id !== undefined) void chrome.tabs.sendMessage(tab.id, { kind: "resignal" }).catch(() => {});
}, () => {});
