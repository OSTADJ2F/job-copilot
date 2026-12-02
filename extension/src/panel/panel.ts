import type { AppView, Digest, PanelCommand, PanelPush, TabError, TabState } from "../shared/types";
import { answerMessage, focusOf, questionList, refocus } from "./questions";
import { coverSection } from "./cover";
import { recordSection } from "./record";
import { resumeSection } from "./resume";

const app = document.getElementById("app")!;
let port: chrome.runtime.Port;

/** All text goes in through textContent: digest text comes from web pages. */
function el(tag: string, cls: string, text?: string): HTMLElement {
  const e = document.createElement(tag);
  e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

const joined = (parts: unknown[], sep: string): string =>
  parts.filter((p) => p !== null && p !== undefined && String(p).trim() !== "").map(String).join(sep);

function years(y: Digest["years_required"]): string {
  if (y === null || y === undefined || y === "") return "";
  return typeof y === "number" || /^\d+$/.test(String(y)) ? `${y}+ yrs` : String(y);
}

function line(cls: string, label: string, items: string[] | undefined): HTMLElement | null {
  const text = joined(items ?? [], "; ");
  if (!text) return null;
  const p = el("p", cls);
  p.append(el("b", "", label), document.createTextNode(` ${text}`));
  return p;
}

function errorText(e: TabError): string {
  if (e.code === "usage_limit") return `Claude usage limit reached — resets ${e.reset_at ?? "later"}`;
  return e.message;
}

const resetMessage = (s: TabState): string => errorText(s.error!);

function digestView(s: TabState): HTMLElement[] {
  const d = s.result?.digest;
  if (!s.result?.found || !d) return [el("p", "status", "No job posting found on this page.")];
  const out: (HTMLElement | null)[] = [];
  out.push(el("h1", "", joined([d.title, d.company], " · ")));
  if (d.one_liner) out.push(el("p", "one-liner", d.one_liner));
  const where = joined([d.location, d.work_mode, d.salary], " · ");
  if (where) out.push(el("p", "meta", where));
  const level = joined([d.seniority, years(d.years_required), joined(d.stack ?? [], ", ")], " · ");
  if (level) out.push(el("p", "meta", level));
  out.push(line("must", "Must:", d.must_have), line("nice", "Nice:", d.nice_to_have));
  const warn = joined([...(d.restrictions ?? []), ...(d.flags ?? [])], " · ");
  if (warn) out.push(el("p", "warn", `⚠ ${warn}`));
  const save = el("button", "save", s.saved ? "Saved" : s.saving ? "Saving…" : "Save") as HTMLButtonElement;
  save.disabled = !!(s.saved || s.saving);
  const key = s.result.key;   // save exactly the digest on screen
  save.addEventListener("click", () => port.postMessage({ kind: "save", key } satisfies PanelCommand));
  out.push(save);
  return out.filter((e): e is HTMLElement => e !== null);
}

// ---- application view

function status(a: AppView): string {
  switch (a.status) {
    case "linking": return "Linking application…";
    case "reading": return "Reading form…";
    case "filling": return `Filling ${a.total ?? 0} fields…`;
    case "done": return "Done — review the highlighted fields";
    case "unlinked": return "This form isn't linked to a job posting.";
    case "ready": return "Auto-fill is off for this site.";
    default: return "";
  }
}

/** A field's line in a list, with a link that scrolls the page to it. */
function fieldLine(tabId: number, item: { id: string; frame: number }, text: string, note?: string): HTMLElement {
  const li = el("li", "");
  li.append(el("span", "", text));
  if (note) li.append(el("span", "note", ` — ${note}`));
  const go = el("button", "link", "scroll to field");
  go.addEventListener("click", () => port.postMessage({ kind: "scroll_to", tabId, frame: item.frame, id: item.id } satisfies PanelCommand));
  li.append(" ", go);
  return li;
}

function list(cls: string, title: string, lines: HTMLElement[]): HTMLElement | null {
  if (!lines.length) return null;
  const box = el("section", cls);
  const ul = el("ul", "");
  ul.append(...lines);
  box.append(el("h2", "", title), ul);
  return box;
}

/** Each question with its controls; answering sends it to the worker, which saves it and fills the field. */
function questions(a: AppView, tabId: number): HTMLElement | null {
  return questionList(a, (q, answer) => port.postMessage(answerMessage(tabId, q, answer)),
    (q) => port.postMessage({ kind: "scroll_to", tabId, frame: q.frame, id: q.id } satisfies PanelCommand));
}

function appView(a: AppView, tabId: number): HTMLElement[] {
  const out: (HTMLElement | null)[] = [];
  if (a.job) {
    const what = joined([a.job.title, a.job.company], " at ") || `job ${a.job.job_id}`;
    out.push(el("h1", "applying", `Applying for: ${what}`));   // Change (picking another saved job) comes with Task 21
  }
  const now = status(a);
  if (now) out.push(el("p", "status", now));
  if (a.counts) {
    const { filled, amber, red } = a.counts;
    out.push(el("p", "counts", `${filled} filled · ${amber} drafted or inferred · ${red} for you`));
  }
  if (a.notice) out.push(el("p", "notice", a.notice));
  if (a.resume && a.job) out.push(resumeSection(a.resume, tabId, a.job.job_id, (c) => port.postMessage(c)));
  if (a.cover && a.job) out.push(coverSection(a.cover, tabId, a.job.job_id, (c) => port.postMessage(c)));
  out.push(questions(a, tabId));
  if (a.job) out.push(recordSection(a.job, a.record, tabId, (c) => port.postMessage(c)));
  out.push(list("amber", "Check these (inferred or drafted)", a.amber.map((x) => fieldLine(tabId, x, x.label, x.reason))));
  out.push(list("red", "Left for you", a.red.map((x) => fieldLine(tabId, x, x.label, x.why))));
  if (!a.autoFill) {
    const fill = el("button", "save", "Fill") as HTMLButtonElement;
    fill.disabled = ["linking", "reading", "filling"].includes(a.status);
    fill.addEventListener("click", () => port.postMessage({ kind: "fill", tabId } satisfies PanelCommand));
    out.push(fill);
  }
  if (a.error && a.error.code !== "helper_disconnected") out.push(el("p", "error", errorText(a.error)));
  return out.filter((e): e is HTMLElement => e !== null);
}

// ---- rendering

function render(push: PanelPush): void {
  const s = push.state;
  const nodes: HTMLElement[] = [];
  if (!push.connected) {
    const p = el("p", "error");
    p.append("Helper not connected — run ", el("code", "", "jf helper-install"), ", then reload the extension");
    nodes.push(p);
  }
  if (push.app && push.tabId !== undefined) {
    nodes.push(...appView(push.app, push.tabId));
    if (s) nodes.push(el("hr", ""));   // the posting's digest below
  }
  if (!s) {
    if (!push.app) nodes.push(el("p", "status", "Open a job posting."));
  } else if (s.status === "reading") {
    nodes.push(el("p", "status", "Reading posting…"));
  } else {
    if (s.status === "ready") nodes.push(...digestView(s));
    // A helper-down error is already explained above.
    if (s.error && s.error.code !== "helper_disconnected") nodes.push(el("p", "error", resetMessage(s)));
  }
  // Every push rebuilds the page: keep focus (and the caret) in the answer control the user is in.
  const focus = focusOf(app, document.activeElement);
  app.replaceChildren(...nodes);
  if (focus) refocus(app, focus);
}

function connect(): void {
  port = chrome.runtime.connect({ name: "panel" });
  const p = port;
  // Tell the worker which window this panel lives in, so it shows that window's active tab.
  chrome.windows.getCurrent().then((w) => {
    if (w.id !== undefined) p.postMessage({ kind: "hello", windowId: w.id } satisfies PanelCommand);
  });
  port.onMessage.addListener((m: PanelPush | { event: string }) => {
    if ("event" in m) return;   // helper events (progress etc.) are not shown yet
    render(m);
  });
  port.onDisconnect.addListener(() => setTimeout(connect, 500));   // the worker was restarted
}

render({ state: null, connected: true });
connect();
