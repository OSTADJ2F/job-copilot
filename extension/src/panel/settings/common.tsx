import type { ComponentChildren } from "preact";
import type { Behaviour, SettingsPatch } from "../../shared/settings";
import type { PanelCommand } from "../../shared/types";

export type Scope = { kind: "all" } | { kind: "site"; host: string };

/** The one patch a behaviour switch sends: to the defaults, or to the site. */
export function behaviourPatch(scope: Scope, patch: Partial<Behaviour>): PanelCommand {
  const p: SettingsPatch = scope.kind === "all" ? { scope: "defaults", patch } : { scope: "site", host: scope.host, patch };
  return { kind: "settings_patch", patch: p };
}

/** A settings section: a heading and its rows; `keywords` let the Find box match it. */
export function Section({ title, label, keywords, children }: { title: string; label?: string; keywords: string; children: ComponentChildren }) {
  return (
    <section class="settings-section" aria-label={label ?? title} data-keywords={`${title} ${keywords}`.toLowerCase()}>
      <h2>{title}</h2>
      {children}
    </section>
  );
}

/** A labelled row: what the setting is (and a line on what it does), then its control. */
export function Row({ label, hint, children }: { label: string; hint?: string; children: ComponentChildren }) {
  return (
    <div class="setting-row">
      <div class="grow"><div>{label}</div>{hint && <div class="muted setting-hint">{hint}</div>}</div>
      {children}
    </div>
  );
}

export const MODE_OPTIONS = [{ value: "auto" as const, label: "By itself" }, { value: "manual" as const, label: "When I ask" }];
