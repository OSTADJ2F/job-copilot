import { applyPatch, clean, DEFAULTS, fromLegacy, resolve, type Behaviour, type Settings, type SettingsPatch } from "../shared/settings";
import { toTabError } from "./util";

/** A key-value storage area: chrome.storage.local or .session, or a fake in tests. `subscribe` hears every
 *  write, this store's own included. */
export interface StorageArea {
  get(key: string): Promise<unknown>;
  set(key: string, value: unknown): Promise<void>;
  subscribe(cb: (key: string, value: unknown) => void): void;
}

type Legacy = () => Promise<Record<string, { auto_digest?: boolean; auto_fill?: boolean }>>;

const KEY = "settings";
const PAUSED = "paused";

/**
 * The worker's view of the settings (spec §5.4): loaded from storage.local, migrated once from the helper's old
 * per-site settings, patched here or anywhere else (a change written elsewhere is heard at once). Tabs paused by
 * the user are kept in storage.session, so a restarted worker still has them.
 */
export class SettingsStore {
  private s: Settings = structuredClone(DEFAULTS);
  private pausedTabs = new Set<number>();
  private cbs: (() => void)[] = [];
  private loaded: Promise<void> | null = null;

  constructor(private readonly local: StorageArea, private readonly session: StorageArea, private readonly legacy: Legacy) {
    local.subscribe((key, value) => {
      if (key !== KEY) return;
      const next = clean(value);
      if (JSON.stringify(next) === JSON.stringify(this.s)) return;   // our own write, heard back
      this.s = next;
      this.fire();
    });
    session.subscribe((key, value) => {
      if (key !== PAUSED) return;
      const next = new Set(Array.isArray(value) ? value.filter((x): x is number => typeof x === "number") : []);
      if ([...next].sort().join() === [...this.pausedTabs].sort().join()) return;
      this.pausedTabs = next;
      this.fire();
    });
  }

  /** Loads; runs the migration from the helper once (retryMigration tries again once the helper answers). */
  ready(): Promise<void> {
    this.loaded ??= this.load();
    return this.loaded;
  }

  private async load(): Promise<void> {
    this.s = clean(await this.local.get(KEY).catch(() => undefined));
    const paused = await this.session.get(PAUSED).catch(() => undefined);
    if (Array.isArray(paused)) this.pausedTabs = new Set(paused.filter((x): x is number => typeof x === "number"));
    await this.migrate();
  }

  /** The migration again, when it has not run yet: the helper answers now. */
  async retryMigration(): Promise<void> {
    await this.ready();
    await this.migrate();
  }

  private migrating: Promise<void> | null = null;

  private migrate(): Promise<void> {
    if (this.s.migrated) return Promise.resolve();
    this.migrating ??= this.migrateOnce().finally(() => { this.migrating = null; });
    return this.migrating;
  }

  private async migrateOnce(): Promise<void> {
    try {
      const old = fromLegacy(await this.legacy());
      // what the user already set in this version wins over the old file
      const sites = { ...this.s.sites };
      for (const [host, p] of Object.entries(old)) sites[host] = { ...p, ...(sites[host] ?? {}) };
      this.s = { ...this.s, sites, migrated: true };
      this.fire();
      await this.local.set(KEY, this.s);
    } catch (e) {
      // a helper that no longer has the old settings (bad_request: an unknown message): nothing will ever move over
      if (toTabError(e).code !== "bad_request") return;   // else it is not there yet: retryMigration tries again
      this.s = { ...this.s, migrated: true };
      this.fire();
      await this.local.set(KEY, this.s);
    }
  }

  all(): Settings { return this.s; }

  behaviour(host: string): Behaviour { return resolve(this.s, host); }

  async patch(p: SettingsPatch): Promise<void> {
    this.s = applyPatch(this.s, p);
    this.fire();
    await this.local.set(KEY, this.s);
  }

  paused(tabId: number): boolean { return this.pausedTabs.has(tabId); }

  async setPaused(tabId: number, on: boolean): Promise<void> {
    if (on === this.pausedTabs.has(tabId)) return;
    if (on) this.pausedTabs.add(tabId); else this.pausedTabs.delete(tabId);
    this.fire();
    await this.session.set(PAUSED, [...this.pausedTabs]);
  }

  forgetTab(tabId: number): void {
    if (!this.pausedTabs.delete(tabId)) return;
    void this.session.set(PAUSED, [...this.pausedTabs]).catch(() => {});
  }

  /** Fires for this store's own patches and for changes written elsewhere. */
  onChange(cb: () => void): void { this.cbs.push(cb); }

  private fire(): void { for (const cb of this.cbs) cb(); }
}

function chromeArea(name: "local" | "session"): StorageArea {
  return {
    get: async (key) => (await chrome.storage[name].get(key))[key],
    set: async (key, value) => { await chrome.storage[name].set({ [key]: value }); },
    subscribe: (cb) => chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== name) return;
      for (const [key, c] of Object.entries(changes)) cb(key, c.newValue);
    }),
  };
}

/** Thin wrappers over chrome.storage (created on first use: tests have no `chrome`). */
export const chromeLocal: StorageArea = {
  get: (k) => chromeArea("local").get(k), set: (k, v) => chromeArea("local").set(k, v), subscribe: (cb) => chromeArea("local").subscribe(cb),
};
export const chromeSession: StorageArea = {
  get: (k) => chromeArea("session").get(k), set: (k, v) => chromeArea("session").set(k, v), subscribe: (cb) => chromeArea("session").subscribe(cb),
};
