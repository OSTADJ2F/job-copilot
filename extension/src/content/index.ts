import { isPosting, postingShown, selectedHint, watchUrl } from "./detect";
import { trackUserEdits } from "./edits";
import { scrollToField } from "./mark";
import { jsonLd, visibleMainText } from "./pagetext";
import { FormSession, settled, watchApplyClicks } from "./session";
import { DOC } from "./fill";
import { armChange, watchSubmit } from "./submit";
import { attachCommand, outlineCommand, trackFilePicks, type Later } from "./upload";
import { waitForPosting } from "./wait";
import type {
  AttachReply, ContentMessage, FileReply, FileRequest, FixAction, FixRequest, FrameCommand, PageMessage,
} from "../shared/types";

const SETTLE_MS = 800;       // first read after page load
const POLL_MS = 200;         // then wait for the posting to be on the page (waitForPosting)
const QUIET_MS = 400;        // its text unchanged this long
const POSTING_TIMEOUT = 8000;   // read what there is by then
let lastSent: string | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;
let generation = 0;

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
  timer = setTimeout(() => void sendPage(first), first ? SETTLE_MS : 0);
}

// ---- application session (every frame) ------------------------------------

let frameId: Promise<number> | null = null;
/** This frame's ID, asked once; a request that failed (the worker restarted mid-call) is asked again next time. */
const frame = (): Promise<number> => (frameId ??= chrome.runtime.sendMessage({ kind: "frame" } satisfies ContentMessage)
  .then((id: unknown) => (typeof id === "number" ? id : 0), (e: unknown) => { frameId = null; throw e; }));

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
const session = new FormSession(document, { frame, send });
/** Restores after the attach replied run in the session's turn too; what they put back goes to the background. */
const later: Later = { run: (work) => session.run(work), report: (restored) => send({ kind: "restored", doc: DOC, restored }) };
chrome.runtime.onMessage.addListener((m: FrameCommand, _sender, reply) => {
  if (m?.kind === "fill") {
    session.fill(m.items, ask, m.doc).then(reply, () => reply([]));   // a plan for another document does nothing
    return true;   // replies once the fills are done
  }
  if (m?.kind === "attach") {   // in the session's turn: reads and fills wait until the page has settled after it
    frame().then((n) => session.run(() => attachCommand(m, filePart, n, { later })))
      .then(reply, (e) => reply({ ok: false, error: String(e), restored: [] } satisfies AttachReply));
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
  if (m?.kind === "outline") reply(outlineCommand(m));
  if (m?.kind === "scroll_to") reply(scrollToField(m.id));
  return undefined;
});
session.start();
// The user's submit: what this frame held goes to the background; a page that changes a lot without navigating
// (a confirmation shown in place) is reported too. A Next or Continue click sends what that step held.
watchSubmit((m) => {
  send({ kind: "submit", ...m });
  armChange((text) => send({ kind: "page_changed", text }));
}, document, (m) => send({ kind: "step", ...m }));

if (window === window.top) {
  schedule(true);
  watchUrl(() => schedule(false));
  watchApplyClicks(document, () => send({ kind: "apply_clicked", url: location.href }));
}
