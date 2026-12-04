import { isPosting, postingShown, selectedHint, watchUrl } from "./detect";
import { trackUserEdits } from "./ownership";
import { scrollToField } from "./mark";
import { jsonLd, visibleMainText } from "./pagetext";
import { settled, watchApplyClicks } from "./settle";
import { abortRun, applyItems, DOC, watchActivity } from "./fill";
import { describeCommand, scanCommand } from "./scan";
import { isOurs } from "./overlay";
import { fieldIdOf, fieldOf, renderMarks, setFrame, setUi, startBadges } from "./overlay/badge";
import { deepActive } from "./snapshot";
import { renderLauncher, setLauncherUi } from "./overlay/launcher";
import { watchForm } from "./watcher";
import { armChange, watchSubmit } from "./submit";
import { siteHost, watchBehaviour } from "./settings";
import { attachCommand, outlineCommand, restoreCommand, trackFilePicks, type Later } from "./upload";
import { undoCommand } from "./undo";
import { waitForPosting } from "./wait";
import { DEFAULTS, type UiSettings } from "../shared/settings";
import type {
  AttachReply, IntentMessage, ContentMessage, FileReply, FileRequest, FixAction, FixRequest, FrameCommand, PageMessage,
} from "../shared/types";

const SETTLE_MS = 800;       // first read after page load
const POLL_MS = 200;         // then wait for the posting to be on the page (waitForPosting)
const QUIET_MS = 400;        // its text unchanged this long
const POSTING_TIMEOUT = 8000;   // read what there is by then
let lastSent: string | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;
let generation = 0;
/** What the site's settings allow now (settings.ts): anything at all, and reading postings by itself. */
let enabled = false;
let readsPostings = false;
/** How the on-page controls show (the user's UI settings). */
let ui: UiSettings = DEFAULTS.ui;
/** A badge's or popover's click: what the user asked for on this field. */
const intent = (i: Omit<IntentMessage, "kind" | "doc">): void => send({ kind: "intent", doc: DOC, ...i });
/** The launcher's: the same, with the background's reply (Open side panel says whether Chrome opened it). */
const intentReply = (i: Omit<IntentMessage, "kind" | "doc">): Promise<unknown> =>
  chrome.runtime.sendMessage({ kind: "intent", doc: DOC, ...i } satisfies ContentMessage).catch(() => ({ ok: false }));
const launcherPos = (p: { x: number; y: number }): void => send({ kind: "ui_patch", patch: { launcherPos: p } });
const hideLauncher = (): void => send({ kind: "ui_patch", patch: { launcher: false } });

/** To the background; a sleeping worker wakes up, a reloaded extension is ignored. */
function send(m: ContentMessage): void {
  try {
    chrome.runtime.sendMessage(m).catch(() => {});
  } catch { /* extension context invalidated */ }
}

// ---- digest (top frame) ---------------------------------------------------

async function sendPage(first: boolean): Promise<void> {
  const mine = ++generation;
  const text = await waitForPosting(() => visibleMainText(document), first ? null : lastSent,
    () => postingShown(document, location.href), POLL_MS, QUIET_MS, POSTING_TIMEOUT);
  if (mine !== generation) return;   // the URL changed again while waiting
  if (!isPosting(document, location.href, text)) return;
  lastSent = text;
  send(pageMessage(text));
}

/** The page as the background digests it (the same for the automatic read and for the panel's Read this posting). */
function pageMessage(text: string): PageMessage {
  const url = location.href;
  return { kind: "page", url, text, jsonld: jsonLd(document), hint: selectedHint(url) };
}

function schedule(first: boolean): void {
  generation++;
  clearTimeout(timer);
  if (!readsPostings) return;
  timer = setTimeout(() => void sendPage(first), first ? SETTLE_MS : 0);
}

// ---- application session (every frame) ------------------------------------

let frameId: Promise<number> | null = null;
/** This frame's ID, asked once; a request that failed (the worker restarted mid-call) is asked again next time. */
const frame = (): Promise<number> => (frameId ??= chrome.runtime.sendMessage({ kind: "frame" } satisfies ContentMessage)
  .then((id: unknown) => (typeof id === "number" ? id : 0), (e: unknown) => { frameId = null; throw e; }));
/** This frame's ID once known: asked as soon as the site is on, so a submit click can use it at once. */
let frameNo: number | undefined;
const knowFrame = (): void => { if (frameNo === undefined) frame().then((n) => { frameNo = n; setFrame(n); }, () => {}); };

/** Field fix through the background (Claude via the helper, with the tab's job). */
async function ask(req: FixRequest): Promise<FixAction[]> {
  const r: unknown = await chrome.runtime.sendMessage({ kind: "field_fix", ...req } satisfies ContentMessage).catch(() => null);
  return Array.isArray(r) ? (r as FixAction[]) : [];
}

/** One part of a file to upload, through the background (the helper, for the tab's job). */
const filePart = (req: FileRequest): Promise<FileReply | null> =>
  chrome.runtime.sendMessage(req satisfies ContentMessage).catch(() => null);

trackUserEdits();
trackFilePicks();
/** The field the user last right-clicked (the right-click menu acts on it). */
let rightClicked: HTMLElement | null = null;
document.addEventListener("contextmenu", (e) => { rightClicked = fieldOf(e.composedPath()[0] ?? e.target); }, true);
// Reads (scans) and fills take turns.
let lock: Promise<unknown> = Promise.resolve();
const turn = <T>(work: () => Promise<T>): Promise<T> => { const r = lock.then(work); lock = r.catch(() => undefined); return r; };
/** This frame's ID for a scan: a request that failed (the worker restarted mid-call) is asked again, up to 3 times. */
async function frameNow(tries = 3): Promise<number> {
  try { return await frame(); } catch (e) {
    if (tries <= 1) throw e;
    await new Promise((r) => setTimeout(r, 200));
    return frameNow(tries - 1);
  }
}
/** Restores after the attach replied run in turn too; what they put back goes to the background. */
const later: Later = { run: (work) => turn(work),
  report: (restored, changed) => send({ kind: "restored", doc: DOC, restored, ...(changed?.length ? { changed } : {}) }) };
chrome.runtime.onMessage.addListener((m: FrameCommand, _sender, reply) => {
  // a site that is Off reads and writes nothing
  if (!enabled && (m?.kind === "fill" || m?.kind === "undo" || m?.kind === "scan" || m?.kind === "describe")) {
    reply(m.kind === "fill" || m.kind === "undo" ? [] : null);
    return undefined;
  }
  if (m?.kind === "fill") {
    turn(() => applyItems(m.items, { ask, doc: m.doc, run: m.run, explicit: m.explicit })).then(reply, () => reply([]));
    return true;   // replies once the fills are done (a plan for another document does nothing)
  }
  if (m?.kind === "abort") { abortRun(m.run); reply(true); return undefined; }
  if (m?.kind === "undo") {   // the earlier values back, in turn with fills (another document's undo does nothing)
    turn(() => undoCommand(m)).then(reply, () => reply([]));
    return true;
  }
  if (m?.kind === "scan") {   // the background's scan: this frame's fields, read in turn with fills
    frameNow().then((n) => turn(() => scanCommand(document, n, m.scope, m.probe))).then(reply, () => reply(null));
    return true;
  }
  if (m?.kind === "describe") { reply(describeCommand(document)); return undefined; }
  if (m?.kind === "attach") {
    frame().then((n) => turn(() => attachCommand(m, filePart, n, { later })))
      .then(reply, (e) => reply({ ok: false, error: String(e), restored: [] } satisfies AttachReply));
    return true;
  }
  if (m?.kind === "restore") {   // Restore mine, after a site's résumé parser: in turn with fills
    turn(async () => await restoreCommand(m)).then(reply, () => reply([]));
    return true;
  }
  if (m?.kind === "page_text") {   // the page after a submit, once it has settled (the background asks again while this isn't loaded)
    settled(document).then(() => reply(visibleMainText(document, 20000)), () => reply(null));
    return true;
  }
  if (m?.kind === "read_page" && window === window.top) {   // the panel's Read this posting
    reply(pageMessage(visibleMainText(document)));
    return undefined;
  }
  if (m?.kind === "marks") {   // the badges of this document's fields
    if (enabled && m.doc === DOC) renderMarks(m.entries, ui, intent, m.docs, !!m.choosing);
    reply(true);
    return undefined;
  }
  if (m?.kind === "focused_field") {   // the Fill-the-focused-field shortcut: only the frame that has the focus answers
    const f = enabled && document.hasFocus() ? fieldOf(deepActive(document)) : null;
    (f ? fieldIdOf(f) : Promise.resolve(null)).then(reply, () => reply(null));
    return true;
  }
  if (m?.kind === "context_field") {   // the right-click menu's field
    const f = enabled ? rightClicked : null;
    (f && f.isConnected ? fieldIdOf(f) : Promise.resolve(null)).then(reply, () => reply(null));
    return true;
  }
  if (m?.kind === "launcher") {   // the top frame's launcher
    renderLauncher(enabled ? m.state : null, ui, intentReply, launcherPos, hideLauncher);
    reply(true);
    return undefined;
  }
  if (m?.kind === "resignal") {   // a restarted worker: what it drew is stale until it hears the form again
    if (enabled) {
      renderMarks([], ui, intent, [], false);
      if (window === window.top) renderLauncher(null, ui, intentReply, launcherPos, hideLauncher);
      watching?.again();
    }
    reply(true);
    return undefined;
  }
  if (m?.kind === "outline") reply(outlineCommand(m));
  if (m?.kind === "scroll_to") reply(scrollToField(m.id));
  return undefined;
});
/** What runs while the site is on: what the form looks like now, cheaply (nothing is read); the user's typing, which
 *  pauses a fill; and the user's submit: what this frame held goes to the background (with a passive scan of the form,
 *  so a form filled by hand counts too); a page that changes a lot without navigating (a confirmation shown in place)
 *  is reported too. A Next or Continue click sends what that step held. */
let watching: ReturnType<typeof watchForm> | undefined;
function start(): () => void {
  knowFrame();
  const stops = [
    (watching = watchForm(document, (s) => send({ kind: "signal", doc: DOC, ...s }), { ignore: isOurs })),
    watchActivity(document, (id, focus) => send({ kind: "activity", doc: DOC, ...(id ? { id } : {}), ...(focus ? { focus } : {}) })),
    watchSubmit((m) => {
      send({ kind: "submit", ...m });
      armChange((text) => send({ kind: "page_changed", text }));
    }, document, (m) => send({ kind: "step", ...m }), () => frameNo),
    startBadges(document),
  ];
  return () => { for (const stop of stops) stop(); };
}

let stop: (() => void) | null = null;
// The site's settings, at once and on every change (no reload): Off stops everything; postings are read by themselves
// only when the site says so (the panel's Read this posting always works).
watchBehaviour(siteHost(), (b, u) => {
  enabled = b.enabled;
  ui = u;
  if (enabled) { setUi(u); setLauncherUi(u); } else renderLauncher(null, u, intentReply, launcherPos, hideLauncher);
  if (enabled && !stop) stop = start();
  if (!enabled && stop) { stop(); stop = null; }
  const reads = enabled && b.postings === "auto";
  const was = readsPostings;
  readsPostings = reads;
  if (window === window.top && reads && !was) schedule(true);
  if (!reads) { generation++; clearTimeout(timer); }
});

if (window === window.top) {
  watchUrl(() => schedule(false));
  watchApplyClicks(document, () => { if (enabled) send({ kind: "apply_clicked", url: location.href }); });
}
