import type { HelperRequest, HelperResponse } from "../shared/types";

export interface HelperError extends Error { code?: string; reset_at?: string; }

interface Pending { resolve: (v: unknown) => void; reject: (e: Error) => void; }

/** Matches helper replies to the requests that asked for them, by id. */
export class RequestTracker {
  private nextId = 1;
  private pending = new Map<number, Pending>();

  /** `onError` sees every failed reply (the one place to notice a usage limit) before its request rejects. */
  constructor(private readonly onError?: (e: HelperError) => void) {}

  send(type: string, payload: object, post: (m: HelperRequest) => void): Promise<unknown> {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      try {
        post({ ...payload, id, type });
      } catch (e) {
        this.pending.delete(id);
        reject(e as Error);
      }
    });
  }

  receive(m: HelperResponse): void {
    const p = this.pending.get(m.id);
    if (!p) return;
    this.pending.delete(m.id);
    if (m.ok) {
      p.resolve(m.result);
      return;
    }
    const err: HelperError = new Error(`${m.code}: ${m.error}`);
    err.code = m.code;
    if (m.reset_at !== undefined) err.reset_at = m.reset_at;
    try { this.onError?.(err); } catch { /* an observer must not keep the request from failing */ }
    p.reject(err);
  }

  failAll(reason: string): void {
    const all = [...this.pending.values()];
    this.pending.clear();
    for (const p of all) p.reject(new Error(reason));
  }
}
