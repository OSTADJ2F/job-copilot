import type { SiteSettings } from "../shared/types";

/*
 * Per-site settings (spec §6.6): auto-digest and auto-fill, each on by default, kept by the helper
 * (`site_settings`). They are loaded once, with {get: true}, and updated on each set; a load that failed (the helper
 * not connected yet) is tried again the next time they are needed, and meanwhile every site has the defaults.
 */

const ON: SiteSettings = { auto_digest: true, auto_fill: true };

/** A web page's host, lowercased; empty for anything but an http(s) page (chrome://, the extension's own pages, files). */
export function hostOf(url: string | undefined): string {
  try {
    const u = new URL(url ?? "");
    return u.protocol === "http:" || u.protocol === "https:" ? u.hostname.toLowerCase() : "";
  } catch { return ""; }
}

const clean = (v: unknown): SiteSettings => {
  const o = (v ?? {}) as Partial<SiteSettings>;
  return { auto_digest: o.auto_digest !== false, auto_fill: o.auto_fill !== false };
};

export class Sites {
  private map = new Map<string, SiteSettings>();
  private loaded = false;
  private loading: Promise<void> | null = null;

  constructor(private readonly ask: (type: string, payload: object) => Promise<unknown>) {}

  /** Resolves once the settings are loaded, or the load failed (the defaults then stand). */
  ready(): Promise<void> {
    if (this.loaded) return Promise.resolve();
    this.loading ??= this.ask("site_settings", { get: true }).then((r) => {
      const all = (r as { settings?: Record<string, unknown> } | null)?.settings ?? {};
      // a host set while this was loading keeps what the set said
      for (const [host, s] of Object.entries(all)) if (!this.map.has(host)) this.map.set(host, clean(s));
      this.loaded = true;
    }).catch(() => { /* the next call tries again */ }).finally(() => { this.loading = null; });
    return this.loading;
  }

  get(host: string): SiteSettings {
    return this.map.get(host) ?? ON;
  }

  /** Sets what is given for the host; the helper's reply (everything merged) is what is kept. */
  async set(host: string, patch: Partial<SiteSettings>): Promise<SiteSettings> {
    const given: Partial<SiteSettings> = {};
    if (typeof patch.auto_digest === "boolean") given.auto_digest = patch.auto_digest;
    if (typeof patch.auto_fill === "boolean") given.auto_fill = patch.auto_fill;
    const r = await this.ask("site_settings", { host, ...given });
    const s = clean(r);
    this.map.set(host, s);
    return s;
  }
}
