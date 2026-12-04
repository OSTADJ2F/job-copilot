import { presetOf, type Behaviour, type PresetName } from "../shared/settings";
import { isClaudeModel, type ClaudeModel, type PanelCommand, type PanelPush, type UserCommand } from "../shared/types";

/*
 * What the panel shows for the active tab's site: the pause after Claude's usage limit, the manual Read this posting
 * button (shown while nothing is read or shown for the page), the form's controls (Scan, Fill all, Stop, and the
 * fields added since the last scan), and the site's mode and the tab's pause; all but the first only for a web page
 * (a tab with a host: never chrome:// pages or files). Until the new panel replaces them.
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

/** Whether the digest view offers Read this posting: nothing is being read or shown for the page, whatever the
 *  site's setting or a pause (detection can miss a posting; Claude then says whether there is one). */
export const offersRead = (state: { status: string; result?: { found: boolean } } | null): boolean =>
  !state || state.status === "error" || (state.status === "ready" && !state.result?.found);

export function readButton(tabId: number, send: (c: { kind: "read_posting"; tabId: number }) => void): HTMLElement {
  const b = el("button", "save", "Read this posting");
  b.addEventListener("click", () => send({ kind: "read_posting", tabId }));
  return b;
}

/** For a web page: Read this posting (when offered, and the helper is connected), then the site's mode and the
 *  tab's pause. */
export function siteNodes(push: PanelPush, send: (c: PanelCommand) => void): HTMLElement[] {
  if (push.tabId === undefined || !push.host || !push.behaviour) return [];
  const out: HTMLElement[] = [];
  if (push.connected && offersRead(push.state)) {
    out.push(readButton(push.tabId, send));
  }
  out.push(el("hr"), siteSection(push.host, push.behaviour, !!push.paused, push.tabId, send));
  return out;
}

/** The form's controls, while the site is on and a frame shows a form: what was found, "N new fields — Scan new",
 *  Scan, Fill all, and Stop while a run goes. */
export function formNodes(push: PanelPush, send: (c: PanelCommand) => void): HTMLElement[] {
  const f = push.form, tabId = push.tabId;
  if (tabId === undefined || !f || !push.behaviour?.enabled || (!f.found && !f.run)) return [];
  const cmd = (action: UserCommand["action"]): void => send({ kind: "cmd", tabId, action });
  const button = (text: string, action: UserCommand["action"], cls = "save"): HTMLButtonElement => {
    const b = el("button", cls, text);
    b.addEventListener("click", () => cmd(action));
    return b;
  };
  const out: HTMLElement[] = [];
  const box = el("section", "form");
  if (!f.scanned) box.append(el("p", "status", `Form found · ${f.fields} field${f.fields === 1 ? "" : "s"} — press Scan to read it`));
  else if (f.fresh > 0) {
    const p = el("p", "notice", `${f.fresh} new field${f.fresh === 1 ? "" : "s"} — `);
    p.append(button("Scan new", "scan_fresh", "link"));
    box.append(p);
  }
  const bar = el("div", "actions");
  const busy = !!f.run && !f.run.paused;
  const scan = button("Scan", "scan"), fill = button("Fill all", "fill_all");
  scan.disabled = busy;
  fill.disabled = busy || !f.scanned;
  bar.append(scan, fill);
  if (f.run) bar.append(button(f.run.paused ? "Resume" : "Stop", f.run.paused ? "resume" : "stop", "link"));
  box.append(bar);
  out.push(box);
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

const MODES: [PresetName, string][] = [["manual", "Manual"], ["assist", "Assist"], ["auto", "Auto"], ["off", "Off"]];

/** The site's mode (a preset; "Custom" when the switches match none) and the tab's pause. */
export function siteSection(host: string, b: Behaviour, paused: boolean, tabId: number, send: (c: PanelCommand) => void): HTMLElement {
  const box = el("section", "site");
  box.append(el("h2", "", `Settings for ${host}`));
  const mode = el("label", "toggle");
  const select = el("select");
  const now = presetOf(b);
  for (const [value, label] of [...MODES, ...(now === "custom" ? [["custom", "Custom"]] : [])]) {
    const o = el("option", "", label);
    o.value = value;
    select.append(o);
  }
  select.value = now;
  select.addEventListener("change", () => {
    const m = MODES.find(([v]) => v === select.value)?.[0];
    if (m) send({ kind: "cmd", tabId, action: "set_mode", mode: m });
  });
  mode.append("Mode ", select);
  const pause = el("label", "toggle");
  const cb = el("input");
  cb.type = "checkbox";
  cb.checked = paused;
  cb.addEventListener("change", () => send({ kind: "cmd", tabId, action: cb.checked ? "pause_tab" : "unpause_tab" }));
  pause.append(cb, " Pause this tab");
  box.append(mode, pause);
  return box;
}
