/** The panel's connection to the background: the last push, the view the user is on, and requests answered by rid.
 *  The port is reopened when the worker restarts; requests in flight then fail. */
import type { PanelCommand, PanelPush, PanelReply } from "../shared/types";

export type View = "page" | "jobs" | "answers" | "settings";
export interface PanelStore { push: PanelPush; view: View; }

export interface PanelConnection {
  send(c: PanelCommand): void;
  call(make: (rid: number) => PanelCommand): Promise<unknown>;
  setView(v: View): void;
}

export function connect(onChange: (s: PanelStore) => void): PanelConnection {
  let store: PanelStore = { push: { state: null, connected: true }, view: "page" };
  let port: chrome.runtime.Port | null = null;
  let nextRid = 1;
  const pending = new Map<number, { ok(r: unknown): void; fail(e: Error): void }>();
  const set = (s: Partial<PanelStore>): void => { store = { ...store, ...s }; onChange(store); };

  const open = (): void => {
    const p = chrome.runtime.connect({ name: "panel" });
    port = p;
    // the worker shows this window's active tab
    chrome.windows.getCurrent().then((w) => {
      if (w.id !== undefined) p.postMessage({ kind: "hello", windowId: w.id } satisfies PanelCommand);
    });
    p.onMessage.addListener((m: PanelPush | PanelReply | { event: string }) => {
      if ("event" in m) return;
      if ("kind" in m) {
        const r = pending.get(m.rid);
        if (!r) return;
        pending.delete(m.rid);
        if (m.ok) r.ok(m.result); else r.fail(new Error(m.error || "failed"));
        return;
      }
      set({ push: m });
    });
    p.onDisconnect.addListener(() => {
      for (const r of pending.values()) r.fail(new Error("the extension restarted"));
      pending.clear();
      port = null;
      setTimeout(open, 500);
    });
  };
  open();

  return {
    send(c) { try { port?.postMessage(c); } catch { /* reconnecting: the push that follows shows the state */ } },
    call(make) {
      const rid = nextRid++;
      return new Promise((ok, fail) => {
        if (!port) { fail(new Error("the extension restarted")); return; }
        pending.set(rid, { ok, fail });
        try { port.postMessage(make(rid)); } catch (e) { pending.delete(rid); fail(e as Error); }
      });
    },
    setView(view) { if (view !== store.view) set({ view }); },
  };
}
