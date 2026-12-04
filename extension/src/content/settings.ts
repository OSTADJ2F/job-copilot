import { chromeLocal, chromeSession, type StorageArea } from "../background/settings";
import { clean, resolve, type Behaviour, type UiSettings } from "../shared/settings";

export { chromeLocal, chromeSession };

/** The site whose settings this frame follows: the tab's (its top frame's host), as the worker resolves it, so a form
 *  embedded from another site (a Greenhouse board in a company's careers page) follows the page the user set. */
export function siteHost(win: Window = window): string {
  if (win === win.top) return win.location.hostname;
  const anc = win.location.ancestorOrigins;
  if (anc && anc.length) {
    try { return new URL(anc[anc.length - 1]).hostname; } catch { /* below */ }
  }
  try { return win.top!.location.hostname; } catch { return win.location.hostname; }   // cross-origin: no top access
}

/** Calls `cb` with the host's behaviour and the UI settings at once (as soon as storage answers) and on every
 *  change, wherever it was written. Returns a function that stops it. */
export function watchBehaviour(host: string, cb: (b: Behaviour, ui: UiSettings) => void, area: StorageArea = chromeLocal): () => void {
  let on = true;
  let last = "";
  const tell = (v: unknown) => {
    if (!on) return;
    const s = clean(v);
    const b = resolve(s, host);
    const key = JSON.stringify([b, s.ui]);
    if (key === last) return;
    last = key;
    cb(b, s.ui);
  };
  area.subscribe((key, value) => { if (key === "settings") tell(value); });
  void area.get("settings").then(tell, () => tell(undefined));
  return () => { on = false; };
}
