import { useEffect, useState } from "preact/hooks";
import { OPEN_STATUSES } from "../shared/status";
import type { JobRow } from "../shared/types";
import { Button } from "../ui/components/Button";
import type { PanelConnection } from "./store";

const rowsOf = (r: unknown): JobRow[] => (Array.isArray((r as { jobs?: unknown })?.jobs) ? (r as { jobs: JobRow[] }).jobs : []);

/** A list of the user's open jobs (all but `except`) to pick one from. */
export function JobPicker({ title, except, conn, pick, close, extra }: {
  title: string; except?: string; conn: PanelConnection; pick: (job: JobRow) => void; close: () => void;
  extra?: preact.ComponentChildren;
}) {
  const [rows, setRows] = useState<JobRow[] | undefined>();
  const [error, setError] = useState<string | undefined>();
  useEffect(() => {
    let live = true;
    conn.call((rid) => ({ kind: "jobs_load", rid })).then((r) => { if (live) setRows(rowsOf(r)); },
      (e: Error) => { if (live) setError(e.message); });
    return () => { live = false; };
  }, []);
  const open = (rows ?? []).filter((j) => OPEN_STATUSES.includes(j.status) && j.key !== except);
  return (
    <div class="picker" role="group" aria-label={title}>
      {extra}
      {error ? <p class="error">Couldn't load your jobs: {error}</p>
        : !rows ? <p class="muted">Loading…</p>
        : !open.length ? <p class="muted">No other saved jobs.</p>
        : <ul>{open.map((j) => (
          <li><Button kind="ghost" onClick={() => { pick(j); close(); }}>{`${j.company} — ${j.title}`}</Button>
            {" "}<span class="muted">({j.status})</span></li>
        ))}</ul>}
      <Button kind="ghost" onClick={close}>Cancel</Button>
    </div>
  );
}
