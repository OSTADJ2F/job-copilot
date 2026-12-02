import type { Digest, PanelCommand, PanelPush, TabState } from "../shared/types";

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

function resetMessage(s: TabState): string {
  const e = s.error!;
  if (e.code === "usage_limit") return `Claude usage limit reached — resets ${e.reset_at ?? "later"}`;
  return e.message;
}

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

function render(push: PanelPush): void {
  const s = push.state;
  const nodes: HTMLElement[] = [];
  if (!push.connected) {
    const p = el("p", "error");
    p.append("Helper not connected — run ", el("code", "", "jf helper-install"), ", then reload the extension");
    nodes.push(p);
  }
  if (!s) {
    nodes.push(el("p", "status", "Open a job posting."));
  } else if (s.status === "reading") {
    nodes.push(el("p", "status", "Reading posting…"));
  } else {
    if (s.status === "ready") nodes.push(...digestView(s));
    // A helper-down error is already explained above.
    if (s.error && s.error.code !== "helper_disconnected") nodes.push(el("p", "error", resetMessage(s)));
  }
  app.replaceChildren(...nodes);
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
