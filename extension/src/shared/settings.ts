/** What the extension may do by itself, per site, and how its on-page UI looks. Kept in chrome.storage.local
 *  under "settings"; every part (worker, frames, panel) reads it directly. Pure: no chrome API here. */

export type Mode = "auto" | "manual";
export type PresetName = "off" | "manual" | "assist" | "auto";
export type Category = "contact" | "work_auth" | "experience" | "education" | "question" | "eeo" | "salary"
  | "document" | "consent" | "other";
export const CATEGORIES: Category[] = ["contact", "work_auth", "experience", "education", "question", "eeo", "salary",
  "document", "consent", "other"];

export interface Behaviour {
  enabled: boolean; postings: Mode; scan: Mode; suggest: Mode; fill: Mode;
  pageChanges: "ignore" | "notify" | "suggest" | "fill"; replacePrefilled: boolean; tailor: Mode; attachResume: Mode;
  coverLetter: Mode; restoreAfterParser: "ask" | "always" | "never"; pauseWhenTyping: boolean;
}
export interface UiSettings {
  badges: "focus" | "always" | "off"; badgeSide: "inside" | "outside"; launcher: boolean; outlines: boolean;
  launcherPos?: { x: number; y: number };
}
export interface FieldRule { sig: string; label: string; site?: string; action: "never" | "ask" }
export interface Settings {
  v: 1; defaults: Behaviour; sites: Record<string, Partial<Behaviour>>; ui: UiSettings;
  categories: Record<Category, "fill" | "skip">; rules: FieldRule[]; onboarded: boolean; migrated: boolean;
}
export type SettingsPatch =
  | { scope: "defaults"; patch: Partial<Behaviour> } | { scope: "site"; host: string; patch: Partial<Behaviour> | "reset" }
  | { scope: "preset"; host?: string; preset: PresetName }
  | { scope: "ui"; patch: Partial<UiSettings> } | { scope: "categories"; patch: Partial<Record<Category, "fill" | "skip">> }
  | { scope: "rule"; add?: FieldRule; remove?: { sig: string; site?: string } } | { scope: "onboarded" };

const MODE = ["auto", "manual"];
const BOOL = [true, false];
/** The values each behaviour switch may take. */
const BEHAVIOUR: Record<keyof Behaviour, unknown[]> = {
  enabled: BOOL, postings: MODE, scan: MODE, suggest: MODE, fill: MODE,
  pageChanges: ["ignore", "notify", "suggest", "fill"], replacePrefilled: BOOL, tailor: MODE, attachResume: MODE,
  coverLetter: MODE, restoreAfterParser: ["ask", "always", "never"], pauseWhenTyping: BOOL,
};
const UI: Record<Exclude<keyof UiSettings, "launcherPos">, unknown[]> = {
  badges: ["focus", "always", "off"], badgeSide: ["inside", "outside"], launcher: BOOL, outlines: BOOL,
};

export const PRESETS: Record<PresetName, Partial<Behaviour>> = {
  off: { enabled: false },
  manual: { enabled: true, scan: "manual", suggest: "auto", fill: "manual", pageChanges: "notify", attachResume: "manual", coverLetter: "manual" },
  assist: { enabled: true, scan: "auto", suggest: "auto", fill: "manual", pageChanges: "suggest", attachResume: "manual", coverLetter: "manual" },
  auto: { enabled: true, scan: "auto", suggest: "auto", fill: "auto", pageChanges: "suggest", attachResume: "auto", coverLetter: "auto" },
};

const BEHAVIOUR_DEFAULTS: Behaviour = {
  enabled: true, postings: "auto", scan: "manual", suggest: "auto", fill: "manual", pageChanges: "notify",
  replacePrefilled: false, tailor: "auto", attachResume: "manual", coverLetter: "manual", restoreAfterParser: "ask",
  pauseWhenTyping: true,
};

export const DEFAULTS: Settings = {
  v: 1,
  defaults: BEHAVIOUR_DEFAULTS,
  sites: {},
  ui: { badges: "focus", badgeSide: "inside", launcher: true, outlines: true },
  categories: Object.fromEntries(CATEGORIES.map((c) => [c, "fill"])) as Record<Category, "fill" | "skip">,
  rules: [],
  onboarded: false,
  migrated: false,
};

export function resolve(s: Settings, host: string): Behaviour {
  return { ...s.defaults, ...(s.sites[host] ?? {}) };
}

export function presetOf(b: Behaviour): PresetName | "custom" {
  if (!b.enabled) return "off";
  for (const name of ["manual", "assist", "auto"] as PresetName[]) {
    const p = PRESETS[name] as Record<string, unknown>;
    if (Object.keys(p).every((k) => (b as unknown as Record<string, unknown>)[k] === p[k])) return name;
  }
  return "custom";
}

export function withPreset(b: Behaviour, p: PresetName): Behaviour {
  return { ...b, ...PRESETS[p] };
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

/** The valid switches of a partial behaviour; anything unknown or out of range is dropped. */
function cleanPartial(v: unknown): Partial<Behaviour> {
  const out: Record<string, unknown> = {};
  if (!isObj(v)) return out;
  for (const [k, allowed] of Object.entries(BEHAVIOUR)) if (k in v && allowed.includes(v[k])) out[k] = v[k];
  return out as Partial<Behaviour>;
}

function cleanUi(v: unknown): UiSettings {
  const out: Record<string, unknown> = { ...DEFAULTS.ui };
  if (!isObj(v)) return out as unknown as UiSettings;
  for (const [k, allowed] of Object.entries(UI)) if (k in v && allowed.includes(v[k])) out[k] = v[k];
  const pos = v.launcherPos;
  if (isObj(pos) && Number.isFinite(pos.x) && Number.isFinite(pos.y)) out.launcherPos = { x: pos.x, y: pos.y };
  return out as unknown as UiSettings;
}

function cleanRule(v: unknown): FieldRule | null {
  if (!isObj(v) || typeof v.sig !== "string" || typeof v.label !== "string") return null;
  if (v.action !== "never" && v.action !== "ask") return null;
  const r: FieldRule = { sig: v.sig, label: v.label, action: v.action };
  if (typeof v.site === "string") r.site = v.site;
  return r;
}

/** Tolerant: every bad or missing part falls back to DEFAULTS. */
export function clean(v: unknown): Settings {
  if (!isObj(v)) return structuredClone(DEFAULTS);
  const sites: Record<string, Partial<Behaviour>> = {};
  if (isObj(v.sites)) for (const [host, p] of Object.entries(v.sites)) {
    const c = cleanPartial(p);
    if (Object.keys(c).length) sites[host] = c;
  }
  const categories = { ...DEFAULTS.categories };
  if (isObj(v.categories)) for (const c of CATEGORIES) {
    const x = v.categories[c];
    if (x === "fill" || x === "skip") categories[c] = x;
  }
  return {
    v: 1,
    defaults: { ...BEHAVIOUR_DEFAULTS, ...cleanPartial(v.defaults) },
    sites,
    ui: cleanUi(v.ui),
    categories,
    rules: Array.isArray(v.rules) ? v.rules.map(cleanRule).filter((r): r is FieldRule => r !== null) : [],
    onboarded: v.onboarded === true,
    migrated: v.migrated === true,
  };
}

const sameRule = (r: { sig: string; site?: string }, sig: string, site?: string) => r.sig === sig && (r.site ?? null) === (site ?? null);

/** A new Settings with the patch applied; `s` is left as it is. */
export function applyPatch(s: Settings, p: SettingsPatch): Settings {
  const n: Settings = structuredClone(s);
  switch (p.scope) {
    case "defaults":
      n.defaults = { ...n.defaults, ...cleanPartial(p.patch) };
      break;
    case "site":
      if (p.patch === "reset") delete n.sites[p.host];
      else n.sites[p.host] = { ...(n.sites[p.host] ?? {}), ...cleanPartial(p.patch) };
      break;
    case "preset":
      if (p.host === undefined) n.defaults = withPreset(n.defaults, p.preset);
      else n.sites[p.host] = { ...(n.sites[p.host] ?? {}), ...PRESETS[p.preset] };
      break;
    case "ui":
      n.ui = cleanUi({ ...n.ui, ...p.patch });
      break;
    case "categories":
      for (const c of CATEGORIES) {
        const x = p.patch[c];
        if (x === "fill" || x === "skip") n.categories[c] = x;
      }
      break;
    case "rule":
      if (p.remove) n.rules = n.rules.filter((r) => !sameRule(r, p.remove!.sig, p.remove!.site));
      if (p.add) {
        const r = cleanRule(p.add);
        if (r) n.rules = [...n.rules.filter((x) => !sameRule(x, r.sig, r.site)), r];
      }
      break;
    case "onboarded":
      n.onboarded = true;
      break;
  }
  return n;
}

/** The helper's old per-site settings: only "don't read postings here" differs from the new defaults. */
export function fromLegacy(sites: Record<string, { auto_digest?: boolean; auto_fill?: boolean }>): Record<string, Partial<Behaviour>> {
  const out: Record<string, Partial<Behaviour>> = {};
  for (const [host, v] of Object.entries(sites ?? {})) if (v && v.auto_digest === false) out[host] = { postings: "manual" };
  return out;
}

/** What the user's rules say of one field on a site: a rule for this site wins over one for every site, and a rule for
 *  the question wins over its category's switch. undefined: nothing, the field is filled as usual. */
export function fieldRule(s: Settings, host: string, f: { sig: string; category: Category }): "never" | "ask" | undefined {
  const mine = s.rules.filter((r) => r.sig === f.sig && (!r.site || r.site === host));
  const rule = mine.find((r) => r.site) ?? mine[0];
  if (rule) return rule.action;
  return s.categories[f.category] === "skip" ? "never" : undefined;
}
