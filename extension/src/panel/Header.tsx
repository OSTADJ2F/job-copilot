import { useEffect, useState } from "preact/hooks";
import { presetOf, type PresetName } from "../shared/settings";
import { OPEN_STATUSES } from "../shared/status";
import type { JobRow, PanelPush } from "../shared/types";
import { Button } from "../ui/components/Button";
import { Menu, type MenuItem } from "../ui/components/Menu";
import { Toggle } from "../ui/components/Toggle";
import type { PanelConnection } from "./store";

const MODES: { preset: PresetName; label: string }[] = [
  { preset: "manual", label: "Manual" }, { preset: "assist", label: "Assist" }, { preset: "auto", label: "Auto" },
  { preset: "off", label: "Off" },
];
const MODE_LABEL: Record<PresetName | "custom", string> = { manual: "Manual", assist: "Assist", auto: "Auto", off: "Off", custom: "Custom" };

const rowsOf = (r: unknown): JobRow[] => (Array.isArray((r as { jobs?: unknown })?.jobs) ? (r as { jobs: JobRow[] }).jobs : []);

/** Apply for a different job: the user's open jobs other than this one. */
function Picker({ tabId, current, conn, close }: { tabId: number; current: string; conn: PanelConnection; close: () => void }) {
  const [rows, setRows] = useState<JobRow[] | undefined>();
  const [error, setError] = useState<string | undefined>();
  useEffect(() => {
    let live = true;
    conn.call((rid) => ({ kind: "jobs_load", rid })).then((r) => { if (live) setRows(rowsOf(r)); },
      (e: Error) => { if (live) setError(e.message); });
    return () => { live = false; };
  }, [tabId]);
  const open = (rows ?? []).filter((j) => OPEN_STATUSES.includes(j.status) && j.key !== current);
  return (
    <div class="picker" role="group" aria-label="Apply for a different job">
      {error ? <p class="error">Couldn't load your jobs: {error}</p>
        : !rows ? <p class="muted">Loading…</p>
        : !open.length ? <p class="muted">No other saved jobs.</p>
        : <ul>{open.map((j) => (
          <li><Button kind="ghost" onClick={() => { conn.send({ kind: "change_job", tabId, key: j.key }); close(); }}>
            {`${j.company} — ${j.title}`}</Button> <span class="muted">({j.status})</span></li>
        ))}</ul>}
      <Button kind="ghost" onClick={close}>Cancel</Button>
    </div>
  );
}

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
      {picking && job && tabId !== undefined && <Picker tabId={tabId} current={job.key} conn={conn} close={() => setPicking(false)} />}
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
