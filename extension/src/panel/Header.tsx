import { useEffect, useState } from "preact/hooks";
import { presetOf, type PresetName } from "../shared/settings";
import type { PanelPush } from "../shared/types";
import { Button } from "../ui/components/Button";
import { Menu, type MenuItem } from "../ui/components/Menu";
import { Toggle } from "../ui/components/Toggle";
import { JobPicker } from "./JobPicker";
import type { PanelConnection } from "./store";

const MODES: { preset: PresetName; label: string }[] = [
  { preset: "manual", label: "Manual" }, { preset: "assist", label: "Assist" }, { preset: "auto", label: "Auto" },
  { preset: "off", label: "Off" },
];
const MODE_LABEL: Record<PresetName | "custom", string> = { manual: "Manual", assist: "Assist", auto: "Auto", off: "Off", custom: "Custom" };

export function Header({ push, conn }: { push: PanelPush; conn: PanelConnection }) {
  const [picking, setPicking] = useState(false);
  const tabId = push.tabId;
  useEffect(() => setPicking(false), [tabId, push.app?.job?.key]);
  const job = push.app?.job;
  const match = !job ? push.form?.match : undefined;
  const mode = push.behaviour ? presetOf(push.behaviour) : null;
  const items: MenuItem[] = push.host ? [
    ...MODES.map((m) => ({ label: m.label, checked: mode === m.preset,
      onSelect: () => conn.send({ kind: "settings_patch", patch: { scope: "preset", host: push.host, preset: m.preset } }) })),
    { label: "Custom…", onSelect: () => conn.setView("settings") },
  ] : [];
  return (
    <header class="panel-head">
      <div class="head-row">
        <strong class="product">Job Copilot</strong>
        <span class={`dot ${push.connected ? "dot-ok" : "dot-err"}`} role="img"
          aria-label={push.connected ? "Helper connected" : "Helper not connected"}
          title={push.connected ? "Helper connected" : "Helper not connected"} />
        {push.host && <span class="host muted" title="This tab's site">{push.host}</span>}
      </div>
      {job && tabId !== undefined && (
        <div class="head-row job">
          <span class="grow">Applying for <strong>{job.title ?? "this job"}</strong>{job.company ? ` · ${job.company}` : ""}</span>
          <Button kind="ghost" onClick={() => setPicking(!picking)}>Change</Button>
        </div>
      )}
      {picking && job && tabId !== undefined && (
        <JobPicker title="Apply for a different job" except={job.key} conn={conn} close={() => setPicking(false)}
          pick={(j) => conn.send({ kind: "change_job", tabId, key: j.key })} />
      )}
      {match && (
        <div class="head-row job">
          <span class="grow muted">Looks like: <strong>{match.title ?? "a saved job"}</strong>{match.company ? ` · ${match.company}` : ""}</span>
        </div>
      )}
      {push.host && mode && tabId !== undefined && (
        <div class="head-row">
          <Menu label="Mode" items={items} title="What Job Copilot does on this site">{`Mode: ${MODE_LABEL[mode]}`}</Menu>
          {push.behaviour?.enabled && (
            <Toggle checked={!!push.paused} label="Pause tab"
              onChange={(on) => conn.send({ kind: "cmd", tabId, action: on ? "pause_tab" : "unpause_tab" })} />
          )}
        </div>
      )}
    </header>
  );
}
