import type { AppView, Digest, JobRow, PanelCommand, PanelPush, PanelReply, TabError, TabState } from "../shared/types";
import { answerMessage, focusOf, questionList, refocus } from "./questions";
import { coverSection } from "./cover";
import { changePicker, jobsSection, newJobsState } from "./jobs";
import { recordSection } from "./record";
import { resumeSection } from "./resume";
import { offersRead, pauseText, readButton, siteSection } from "./site";

const app = document.getElementById("app")!;
let port: chrome.runtime.Port;

// ---- requests the panel makes of the background (jobs): answered by rid

let nextRid = 1;
const pending = new Map<number, { ok(r: unknown): void; fail(e: Error): void }>();

function call(make: (rid: number) => PanelCommand): Promise<unknown> {
  const rid = nextRid++;
  return new Promise((ok, fail) => {
    pending.set(rid, { ok, fail });
    try { port.postMessage(make(rid)); } catch (e) { pending.delete(rid); fail(e as Error); }
  });
}

function onReply(m: PanelReply): void {
  const p = pending.get(m.rid);
  if (!p) return;
  pending.delete(m.rid);
  if (m.ok) p.ok(m.result); else p.fail(new Error(m.error || "failed"));
}

// ---- which view: This page, or My jobs

type View = "page" | "jobs";
let view = "page" as View;
let last: PanelPush = { state: null, connected: true };
const jobs = newJobsState();
/** The Change picker of a tab's application view, with the jobs it offers. */
let picker: { tabId: number; rows?: JobRow[]; error?: string } | null = null;

const rowsOf = (r: unknown): JobRow[] => (Array.isArray((r as { jobs?: unknown })?.jobs) ? (r as { jobs: JobRow[] }).jobs : []);

function loadJobs(): void {
  call((rid) => ({ kind: "jobs_load", rid })).then(
    (r) => { jobs.rows = rowsOf(r); jobs.error = undefined; },
    (e: Error) => { jobs.error = e.message; },
  ).then(() => { if (view === "jobs") draw(); });
}

function updateJob(jobId: number, change: { status?: string; note?: string }): void {
  jobs.busy.add(jobId);
  jobs.failed.delete(jobId);
  draw();
  call((rid) => ({ kind: "job_update", rid, job_id: jobId, ...change })).then(
    () => { if (change.note) jobs.drafts.delete(jobId); jobs.busy.delete(jobId); loadJobs(); },
    (e: Error) => { jobs.busy.delete(jobId); jobs.failed.set(jobId, e.message); if (view === "jobs") draw(); },
  );
}

/** My jobs' Mark applied: the helper records the application (mark_applied); a job it leaves as it is says why. */
function markApplied(jobId: number, key: string): void {
  jobs.busy.add(jobId);
  jobs.failed.delete(jobId);
  draw();
  call((rid) => ({ kind: "job_mark_applied", rid, job_id: jobId, key })).then(
    (r) => {
      const { status, note } = (r ?? {}) as { status?: string; note?: string };
      if (status !== "applied") jobs.failed.set(jobId, note ?? `the job is ${status ?? "unchanged"}`);
      jobs.busy.delete(jobId);
      loadJobs();
    },
    (e: Error) => { jobs.busy.delete(jobId); jobs.failed.set(jobId, e.message); if (view === "jobs") draw(); },
  );
}

function openPicker(tabId: number): void {
  const mine: NonNullable<typeof picker> = { tabId };
  picker = mine;
  call((rid) => ({ kind: "jobs_load", rid })).then(
    (r) => { mine.rows = rowsOf(r); },
    (e: Error) => { mine.error = e.message; },
  ).then(() => { if (picker === mine) draw(); });
  draw();
}

function show(next: View): void {
  view = next;
  if (next === "jobs") loadJobs();
  draw();
}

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
    const head = el("h1", "applying", `Applying for: ${what}`);
    const change = el("button", "link", "Change");
    change.addEventListener("click", () => openPicker(tabId));
    head.append(" ", change);
    out.push(head);
    if (picker?.tabId === tabId) {
      out.push(changePicker(picker.rows, picker.error, a.job.key,
        (key) => { picker = null; port.postMessage({ kind: "change_job", tabId, key } satisfies PanelCommand); draw(); },
        () => { picker = null; draw(); }));
    }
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
  if (!a.autoFill && !a.formless) {
    const fill = el("button", "save", "Fill") as HTMLButtonElement;
    fill.disabled = ["linking", "reading", "filling"].includes(a.status);
    fill.addEventListener("click", () => port.postMessage({ kind: "fill", tabId } satisfies PanelCommand));
    out.push(fill);
  }
  if (a.error && a.error.code !== "helper_disconnected") out.push(el("p", "error", errorText(a.error)));
  return out.filter((e): e is HTMLElement => e !== null);
}

// ---- rendering

function pageNodes(push: PanelPush): HTMLElement[] {
  const s = push.state;
  const nodes: HTMLElement[] = [];
  if (push.pausedUntil !== undefined) nodes.push(el("p", "notice", pauseText(push.pausedUntil)));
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
  // Automatic reading is off for the site or paused: the user reads the posting by hand.
  if (push.tabId !== undefined && push.connected && offersRead(push.site?.auto_digest !== false, push.pausedUntil !== undefined, s)) {
    nodes.push(readButton(push.tabId, (c) => port.postMessage(c satisfies PanelCommand)));
  }
  if (push.host && push.site) {
    nodes.push(el("hr", ""), siteSection(push.host, push.site, (c) => port.postMessage(c satisfies PanelCommand)));
  }
  return nodes;
}

const NAV: [View, string][] = [["page", "This page"], ["jobs", "My jobs"]];

function nav(): HTMLElement {
  const bar = el("div", "actions nav");
  for (const [id, label] of NAV) {
    const b = el("button", id === view ? "save" : "link", label);
    b.addEventListener("click", () => { if (id !== view) show(id); });
    bar.append(b);
  }
  return bar;
}

function draw(): void {
  const nodes = [nav(), ...(view === "jobs" ? [jobsSection(jobs, { update: updateJob, markApplied, reload: loadJobs })] : pageNodes(last))];
  // Every draw rebuilds the page: keep focus (and the caret) in the answer control the user is in.
  const focus = focusOf(app, document.activeElement);
  app.replaceChildren(...nodes);
  if (focus) refocus(app, focus);
}

function render(push: PanelPush): void {
  last = push;
  if (picker && picker.tabId !== push.tabId) picker = null;
  if (view === "page") draw();   // My jobs does not change with the tab: it keeps the notes being typed
}

function connect(): void {
  port = chrome.runtime.connect({ name: "panel" });
  const p = port;
  // Tell the worker which window this panel lives in, so it shows that window's active tab.
  chrome.windows.getCurrent().then((w) => {
    if (w.id !== undefined) p.postMessage({ kind: "hello", windowId: w.id } satisfies PanelCommand);
  });
  port.onMessage.addListener((m: PanelPush | PanelReply | { event: string }) => {
    if ("event" in m) return;   // helper events (progress etc.) are not shown yet
    if ("kind" in m) { onReply(m); return; }
    render(m);
  });
  port.onDisconnect.addListener(() => {   // the worker was restarted
    for (const p of pending.values()) p.fail(new Error("the extension restarted"));
    pending.clear();
    setTimeout(connect, 500);
  });
}

render({ state: null, connected: true });
connect();
