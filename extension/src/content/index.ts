import { isPosting, selectedHint, watchUrl } from "./detect";
import { jsonLd, visibleMainText } from "./pagetext";
import { waitForNewText } from "./wait";
import type { PageMessage } from "../shared/types";

const SETTLE_MS = 800;       // first read after page load
const POLL_MS = 300;         // after a URL change, wait for the detail pane to show new text
const NEW_TEXT_TIMEOUT = 5000;
let lastSent: string | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;
let generation = 0;

async function send(first: boolean): Promise<void> {
  const mine = ++generation;
  const text = await waitForNewText(() => visibleMainText(document), first ? null : lastSent, POLL_MS, NEW_TEXT_TIMEOUT);
  if (mine !== generation) return;   // the URL changed again while waiting
  const url = location.href;
  if (!isPosting(document, url)) return;
  lastSent = text;
  const msg: PageMessage = { kind: "page", url, text, jsonld: jsonLd(document), hint: selectedHint(url) };
  chrome.runtime.sendMessage(msg).catch(() => { /* worker asleep or extension reloaded */ });
}

function schedule(first: boolean): void {
  generation++;
  clearTimeout(timer);
  timer = setTimeout(() => void send(first), first ? SETTLE_MS : 0);
}

if (window === window.top) {
  schedule(true);
  watchUrl(() => schedule(false));
}
