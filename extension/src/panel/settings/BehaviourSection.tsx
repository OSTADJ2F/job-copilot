import { useState } from "preact/hooks";
import { presetOf, resolve, type Behaviour, type PresetName, type Settings } from "../../shared/settings";
import type { PanelCommand } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { Segmented } from "../../ui/components/Segmented";
import { Toggle } from "../../ui/components/Toggle";
import { behaviourPatch, MODE_OPTIONS, Row, Section, type Scope } from "./common";

export const PRESET_CARDS: { preset: PresetName; title: string; line: string }[] = [
  { preset: "manual", title: "Manual", line: "Reads a form only when you press Scan; suggests values; fills when you ask." },
  { preset: "assist", title: "Assist", line: "Reads forms by itself and suggests values; fills when you ask." },
  { preset: "auto", title: "Auto", line: "Reads, suggests and fills empty fields by itself; attaches your résumé." },
  { preset: "off", title: "Off", line: "Does nothing on the page; the panel still works." },
];

/** The scope switch, the four presets and (Customize) every switch the Documents section does not hold. */
export function BehaviourSection({ s, scope, setScope, host, send }: {
  s: Settings; scope: Scope; setScope: (s: Scope) => void; host?: string; send: (c: PanelCommand) => void;
}) {
  const [custom, setCustom] = useState(false);
  const b: Behaviour = scope.kind === "all" ? s.defaults : resolve(s, scope.host);
  const current = presetOf(b);
  const set = (patch: Partial<Behaviour>) => send(behaviourPatch(scope, patch));
  const mode = (key: "postings" | "scan" | "suggest" | "fill", label: string, hint: string) => (
    <Row label={label} hint={hint}>
      <Segmented label={label} value={b[key]} onChange={(v) => set({ [key]: v })} options={MODE_OPTIONS} />
    </Row>
  );
  return (
    <Section title="Behaviour" keywords="mode preset manual assist auto off site customize scan fill suggest posting">
      {host && (
        <div class="setting-row">
          <Segmented label="Settings for" value={scope.kind} onChange={(v) => setScope(v === "all" ? { kind: "all" } : { kind: "site", host })}
            options={[{ value: "all", label: "All sites" }, { value: "site", label: `This site (${host})` }]} />
          {scope.kind === "site" && s.sites[host] && (
            <Button kind="ghost" onClick={() => send({ kind: "settings_patch", patch: { scope: "site", host, patch: "reset" } })}>
              Reset to defaults</Button>
          )}
        </div>
      )}
      <div class="presets" role="radiogroup" aria-label="Preset">
        {PRESET_CARDS.map((p) => (
          <button type="button" role="radio" class="preset" aria-checked={current === p.preset}
            onClick={() => send({ kind: "settings_patch", patch: { scope: "preset", preset: p.preset,
              ...(scope.kind === "site" ? { host: scope.host } : {}) } })}>
            <strong>{p.title}</strong><span class="muted">{p.line}</span>
          </button>
        ))}
      </div>
      <p class="muted preset-now">{current === "custom" ? "Custom: your switches match no preset." : `Now: ${PRESET_CARDS.find((p) => p.preset === current)!.title}`}</p>
      <Button kind="ghost" onClick={() => setCustom(!custom)}>{custom ? "Hide switches" : "Customize"}</Button>
      {custom && (
        <div class="switches">
          <Row label="Job Copilot on" hint="Off: nothing happens on the page by itself or from its icons.">
            <Toggle checked={b.enabled} label="On" onChange={(on) => set({ enabled: on })} />
          </Row>
          {mode("postings", "Read job postings", "A posting is read by Claude when you open it, or when you press Read.")}
          {mode("scan", "Read application forms", "The fields of a form are read when it appears, or when you press Scan.")}
          {mode("suggest", "Suggest values", "After a scan, values are suggested by themselves, or when you ask.")}
          {mode("fill", "Fill fields", "Suggestions are written into empty fields by themselves, or when you ask.")}
          <Row label="When the page adds fields" hint="A form that grows: a new step, or fields that appear after an answer.">
            <select aria-label="When the page adds fields" value={b.pageChanges}
              onChange={(e) => set({ pageChanges: (e.currentTarget as HTMLSelectElement).value as Behaviour["pageChanges"] })}>
              <option value="ignore">Ignore them</option><option value="notify">Tell me</option>
              <option value="suggest">Suggest values</option><option value="fill">Fill them</option>
            </select>
          </Row>
          <Row label="Replace values the site prefilled" hint="Off: a field the site filled in is left as it is, unless you ask.">
            <Toggle checked={b.replacePrefilled} label="Replace" onChange={(on) => set({ replacePrefilled: on })} />
          </Row>
          <Row label="Pause while I type" hint="A fill in progress stops when you type in the form; Resume goes on.">
            <Toggle checked={b.pauseWhenTyping} label="Pause" onChange={(on) => set({ pauseWhenTyping: on })} />
          </Row>
          <p class="muted">The résumé and cover letter switches are under Documents.</p>
        </div>
      )}
    </Section>
  );
}
