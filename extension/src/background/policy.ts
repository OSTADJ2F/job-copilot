import type { Behaviour } from "../shared/settings";
import type { LedgerSummary, SummaryEntry } from "./ledger";

/*
 * The only place automation lives (spec §5.5). Page events and the user's clicks both come here and leave as
 * commands; the orchestrator runs them. Manual and Assist never write by themselves; a paused tab or an Off site
 * does nothing by itself; fields added to a form never bring back fields already handled.
 */

export type PolicyEvent =
  | { kind: "form_seen"; fresh: number } | { kind: "fields_added"; fresh: number }
  | { kind: "scan_done"; ids: string[]; origin: "form" | "fresh"; user: boolean }
  | { kind: "suggest_done"; ids: string[]; origin: "form" | "fresh"; user: boolean }
  | { kind: "resume_ready" } | { kind: "cover_ready" }
  | { kind: "user"; action: "scan" | "scan_fresh" | "suggest" | "fill" | "fill_selected" | "fill_all"; ids?: string[]; replaceSite?: boolean };

export type Command =
  | { do: "scan"; scope: "all" | "fresh"; probe: boolean } | { do: "suggest"; ids: string[] }
  | { do: "fill"; ids: string[]; explicit: boolean; auto: boolean }
  | { do: "attach_resume" } | { do: "deliver_cover" } | { do: "notify"; what: "form" | "fresh"; count: number };

/** An entry an automatic fill may write: a suggestion for an empty field nobody touched, not filled by itself before
 *  in this document — or one the site prefilled, when the user lets automatic fills replace those. */
export function autoEligible(e: SummaryEntry, b: Behaviour): boolean {
  if (e.status !== "suggested" || !e.hasValue || e.skipped || e.autoFilled) return false;
  return (e.empty && e.owner === "none") || (e.owner === "site" && b.replacePrefilled);
}

/** An entry Fill all / Fill selected may write: never the user's, the site's only when asked. */
export function bulkEligible(e: SummaryEntry, replaceSite: boolean): boolean {
  if ((e.status !== "suggested" && e.status !== "failed") || !e.hasValue || e.skipped) return false;
  return e.owner === "none" || e.owner === "extension" || (e.owner === "site" && replaceSite);
}

const fillCmd = (ids: string[], explicit: boolean, auto: boolean): Command[] => ids.length ? [{ do: "fill", ids, explicit, auto }] : [];

export function decide(b: Behaviour, paused: boolean, e: PolicyEvent, l: LedgerSummary, skip: (id: string) => boolean = () => false): Command[] {
  if (!b.enabled) return [];
  if (e.kind === "user") {
    switch (e.action) {
      case "scan": return [{ do: "scan", scope: "all", probe: true }];
      case "scan_fresh": return [{ do: "scan", scope: "fresh", probe: true }];
      case "suggest": {
        const ids = e.ids ?? l.entries.filter((x) => x.status === "scanned" && !x.hasValue).map((x) => x.id);
        return ids.length ? [{ do: "suggest", ids }] : [];
      }
      case "fill": return fillCmd(e.ids ?? [], true, false);
      case "fill_selected":
        return fillCmd(l.entries.filter((x) => x.selected && bulkEligible(x, !!e.replaceSite) && !skip(x.id)).map((x) => x.id), false, false);
      case "fill_all":
        return fillCmd(l.entries.filter((x) => bulkEligible(x, !!e.replaceSite) && !skip(x.id)).map((x) => x.id), false, false);
    }
  }
  // a pause silences what the page set off; what follows from a click (its scan's suggest) still runs
  const fromClick = (e.kind === "scan_done" || e.kind === "suggest_done") && e.user;
  if (paused && !fromClick) return [];
  switch (e.kind) {
    case "form_seen":
      return b.scan === "auto" ? [{ do: "scan", scope: "all", probe: false }] : [{ do: "notify", what: "form", count: e.fresh }];
    case "fields_added":
      if (b.pageChanges === "ignore") return [];
      if (b.pageChanges === "notify") return [{ do: "notify", what: "fresh", count: e.fresh }];
      return [{ do: "scan", scope: "fresh", probe: false }];
    case "scan_done": {
      if (!e.ids.length) return [];
      const go = e.user || e.origin === "form" ? b.suggest === "auto"
        : b.suggest === "auto" && (b.pageChanges === "suggest" || b.pageChanges === "fill");
      return go ? [{ do: "suggest", ids: e.ids }] : [];
    }
    case "suggest_done": {
      if (e.user || b.fill !== "auto") return [];
      if (e.origin === "fresh" && b.pageChanges !== "fill") return [];
      const want = new Set(e.ids);
      return fillCmd(l.entries.filter((x) => want.has(x.id) && autoEligible(x, b) && !skip(x.id)).map((x) => x.id), false, true);
    }
    case "resume_ready":
      return b.attachResume === "auto" && l.resumeField ? [{ do: "attach_resume" }] : [];
    case "cover_ready":
      return b.coverLetter === "auto" && l.coverField ? [{ do: "deliver_cover" }] : [];
  }
}
