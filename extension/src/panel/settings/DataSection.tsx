import { useState } from "preact/hooks";
import { clean, type Settings, type SettingsPatch } from "../../shared/settings";
import type { PanelCommand, PanelPush } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { Row, Section } from "./common";

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

/** The patches that bring a settings file in: the defaults, the page, the categories as the file has them, its
 *  sites and its rules added to the ones kept here. Null: not a Job Copilot settings file. */
export function importPatches(text: string): SettingsPatch[] | null {
  let raw: unknown;
  try { raw = JSON.parse(text); } catch { return null; }
  if (!isObj(raw) || raw.v !== 1 || !["defaults", "sites", "ui", "categories", "rules"].some((k) => k in raw)) return null;
  const s = clean(raw);
  return [
    { scope: "defaults", patch: s.defaults }, { scope: "ui", patch: s.ui }, { scope: "categories", patch: s.categories },
    ...Object.entries(s.sites).map(([host, patch]): SettingsPatch => ({ scope: "site", host, patch })),
    ...s.rules.map((r): SettingsPatch => ({ scope: "rule", add: r })),
  ];
}

export function DataSection({ push, s, send }: { push: PanelPush; s: Settings; send: (c: PanelCommand) => void }) {
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const exportFile = () => {
    const { migrated: _m, onboarded: _o, ...kept } = s;
    const url = URL.createObjectURL(new Blob([JSON.stringify(kept, null, 2)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "job-copilot-settings.json";
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  };
  const importFile = async (input: HTMLInputElement) => {
    const file = input.files?.[0];
    input.value = "";
    if (!file) return;
    const patches = file.size > 1_000_000 ? null : importPatches(await file.text());
    if (!patches) { setNote({ ok: false, text: `${file.name} isn't a Job Copilot settings file; nothing changed.` }); return; }
    for (const patch of patches) send({ kind: "settings_patch", patch });
    setNote({ ok: true, text: `Settings from ${file.name} are in.` });
  };
  return (
    <Section title="Data" keywords="helper version export import backup setup">
      <Row label="Helper">
        <span class={push.connected ? "" : "error"}>{push.connected ? `Connected${push.helperVersion ? ` · version ${push.helperVersion}` : ""}`
          : "Not connected — run jf helper-install, then reload the extension"}</span>
      </Row>
      <Row label="Settings file" hint="Every switch, site and rule as JSON, to keep or to move to another computer.">
        <div class="card-row">
          <Button kind="secondary" icon="download" onClick={exportFile}>Export</Button>
          <label class="btn btn-secondary">Import<input type="file" accept="application/json,.json" class="visually-hidden"
            aria-label="Import settings" onChange={(e) => void importFile(e.currentTarget as HTMLInputElement)} /></label>
        </div>
      </Row>
      {note && <p class={note.ok ? "muted" : "error"} role={note.ok ? "status" : "alert"}>{note.text}</p>}
      <p class="muted">Your profile, résumé and answers live in the job search folder: run /job-setup in Claude Code to change them.</p>
    </Section>
  );
}
