/*
 * The pause after Claude's usage limit (spec §7.2): a `usage_limit` error from the helper pauses automatic reading of
 * postings until the time it reports (`reset_at`, ISO 8601), or for an hour when it reports none or one that has
 * passed. A reported time replaces the end of a pause already running (the latest report is the truth); the default
 * hour never shortens one. The pause is mirrored to a store (chrome.storage.session) so a restarted service worker
 * keeps it. A manual read is never blocked by it.
 */

export const DEFAULT_PAUSE_MS = 60 * 60 * 1000;
const MAX_TIMER_MS = 2 ** 31 - 1;

/** When the pause ends, in ms since the epoch. */
export function pauseUntil(resetAt: string | undefined, now: number): number {
  const t = resetAt ? Date.parse(resetAt) : NaN;
  return Number.isFinite(t) && t > now ? t : now + DEFAULT_PAUSE_MS;
}

export interface PauseStore {
  get(): Promise<number | undefined>;
  set(until: number | null): Promise<void> | void;
}

export class Pause {
  private end: number | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;

  /** `changed` runs when the pause starts and when it ends. */
  constructor(private readonly store: PauseStore, private readonly changed: () => void, private readonly now: () => number = Date.now) {}

  /** The pause the store kept (a restarted worker). A store that fails keeps nothing. */
  async load(): Promise<void> {
    try {
      const saved = await this.store.get();
      if (typeof saved === "number" && saved > this.now() && (this.end === null || saved > this.end)) this.start(saved);
    } catch { /* no store: no kept pause */ }
  }

  /** When the pause ends, or null when not paused. */
  until(): number | null {
    if (this.end !== null && this.end <= this.now()) this.end = null;
    return this.end;
  }

  /** A usage limit was reached: pause until its reset time, or for the default hour, which never shortens a pause
   *  already running. */
  note(resetAt?: string): void {
    const now = this.now(), reported = resetAt ? Date.parse(resetAt) : NaN;
    const end = Number.isFinite(reported) && reported > now ? reported : Math.max(pauseUntil(undefined, now), this.until() ?? 0);
    this.start(end);
    void Promise.resolve().then(() => this.store.set(this.end)).catch(() => { /* not kept across a restart */ });
  }

  private start(end: number): void {
    this.end = end;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => { this.until(); this.changed(); }, Math.min(Math.max(end - this.now(), 0) + 50, MAX_TIMER_MS));
    this.changed();
  }
}
