import { isClaudeModel, type ClaudeModel, type PanelCommand, type PanelPush, type SiteSettings } from "../shared/types";

/*
 * What the panel shows for the active tab's site: the pause after Claude's usage limit, the manual Read this posting
 * button (shown while automatic reading is off for the site or paused), and the two per-site toggles; the last two
 * only for a web page (a tab with a host: never chrome:// pages or files).
 */

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** The time of day (with the weekday when it is not today) a pause ends, in the user's local time. */
export function localTime(until: number, now = Date.now()): string {
  const d = new Date(until);
  const sameDay = d.toDateString() === new Date(now).toDateString();
  return d.toLocaleString([], sameDay ? { hour: "numeric", minute: "2-digit" }
    : { weekday: "short", hour: "numeric", minute: "2-digit" });
}

export const pauseText = (until: number, now = Date.now()): string =>
  `Claude usage limit reached — automatic reading paused until ${localTime(until, now)}`;

/** Whether the digest view offers Read this posting: automatic reading is off or paused, and nothing is being
 *  read or shown for the page. */
export const offersRead = (autoDigest: boolean, paused: boolean, state: { status: string; result?: { found: boolean } } | null): boolean =>
  (!autoDigest || paused) && (!state || state.status === "error" || (state.status === "ready" && !state.result?.found));

export function readButton(tabId: number, send: (c: { kind: "read_posting"; tabId: number }) => void): HTMLElement {
  const b = el("button", "save", "Read this posting");
  b.addEventListener("click", () => send({ kind: "read_posting", tabId }));
  return b;
}

/** For a web page: Read this posting (when offered, and the helper is connected), then the site's settings. */
export function siteNodes(push: PanelPush, send: (c: PanelCommand) => void): HTMLElement[] {
  if (push.tabId === undefined || !push.host || !push.site) return [];
  const out: HTMLElement[] = [];
  if (push.connected && offersRead(push.site.auto_digest !== false, push.pausedUntil !== undefined, push.state)) {
    out.push(readButton(push.tabId, send));
  }
  out.push(el("hr"), siteSection(push.host, push.site, send));
  return out;
}

const MODELS: [ClaudeModel, string][] = [["sonnet", "Sonnet (recommended)"], ["haiku", "Haiku"]];

/** The Claude model every task uses: on every tab while the helper is connected, under the site's settings when
 *  there are any (`belowSite`), else after a rule of its own. */
export function modelNodes(push: PanelPush, send: (c: PanelCommand) => void, belowSite: boolean): HTMLElement[] {
  if (!push.connected || !push.model) return [];
  const box = modelSection(push.model, send);
  return belowSite ? [box] : [el("hr"), box];
}

export function modelSection(model: ClaudeModel, send: (c: { kind: "model_set"; model: ClaudeModel }) => void): HTMLElement {
  const box = el("section", "site");
  box.append(el("h2", "", "Claude model"));
  const select = el("select");
  for (const [value, label] of MODELS) {
    const o = el("option", "", label);
    o.value = value;
    select.append(o);
  }
  select.value = model;
  select.addEventListener("change", () => { if (isClaudeModel(select.value)) send({ kind: "model_set", model: select.value }); });
  box.append(select);
  return box;
}

export function siteSection(host: string, site: SiteSettings,
  send: (c: { kind: "settings_set"; host: string; auto_digest?: boolean; auto_fill?: boolean }) => void): HTMLElement {
  const box = el("section", "site");
  box.append(el("h2", "", `Settings for ${host}`));
  const toggle = (label: string, on: boolean, key: "auto_digest" | "auto_fill"): HTMLElement => {
    const row = el("label", "toggle");
    const cb = el("input");
    cb.type = "checkbox";
    cb.checked = on;
    cb.addEventListener("change", () => send({ kind: "settings_set", host, [key]: cb.checked }));
    row.append(cb, ` ${label}`);
    return row;
  };
  box.append(toggle("Read postings automatically", site.auto_digest, "auto_digest"),
    toggle("Fill forms automatically", site.auto_fill, "auto_fill"));
  return box;
}
