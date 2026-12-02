import { isPosting, selectedHint, watchUrl } from "./detect";
import { jsonLd, visibleMainText } from "./pagetext";
import type { PageMessage } from "../shared/types";

const SETTLE_MS = 800;   // let a single-page app render the detail pane before reading it
let timer: ReturnType<typeof setTimeout> | undefined;

function send(): void {
  const url = location.href;
  if (!isPosting(document, url)) return;
  const msg: PageMessage = {
    kind: "page", url, text: visibleMainText(document), jsonld: jsonLd(document), hint: selectedHint(url),
  };
  chrome.runtime.sendMessage(msg).catch(() => { /* worker asleep or extension reloaded */ });
}

function schedule(): void {
  clearTimeout(timer);
  timer = setTimeout(send, SETTLE_MS);
}

if (window === window.top) {
  schedule();
  watchUrl(schedule);
}
