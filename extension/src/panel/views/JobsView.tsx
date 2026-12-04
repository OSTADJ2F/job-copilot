/** The Jobs view (spec §7.2; ported from panel/jobs.ts): every saved or applied job with its status, Mark applied for a
 *  saved or applying job (the helper's mark_applied, which records the application), a button for each outcome its
 *  status allows, a note box, a text and a status filter, and Documents, which pins the job's files in the dock.
 *  Every row's text comes from the helper (and so from web pages): Preact renders it as text; a link only when http(s). */
import { useEffect, useState } from "preact/hooks";
import { OPEN_STATUSES, OUTCOME_MOVES } from "../../shared/status";
import type { JobRow } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { EmptyState } from "../../ui/components/EmptyState";
import { TextField } from "../../ui/components/TextField";
import type { PanelConnection } from "../store";

/** The unsent note of each job: kept while the panel switches views. */
const drafts = new Map<number, string>();

const cap = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);
const web = (url: string | null): string | null => (url && /^https?:\/\//i.test(url) ? url : null);
const rowsOf = (r: unknown): JobRow[] => (Array.isArray((r as { jobs?: unknown })?.jobs) ? (r as { jobs: JobRow[] }).jobs : []);

function appliedOn(at: string | null): string {
  const d = at ? new Date(at) : null;
  return d && !Number.isNaN(d.getTime()) ? ` · applied ${d.toLocaleDateString()}` : "";
}

function Job({ job, busy, failed, conn, update, markApplied }: {
  job: JobRow; busy: boolean; failed?: string; conn: PanelConnection;
  update: (change: { status?: string; note?: string }) => void; markApplied: () => void;
}) {
  const [note, setNote] = useState(drafts.get(job.id) ?? "");
  const moves = OUTCOME_MOVES[job.status] ?? [];
  const open = OPEN_STATUSES.includes(job.status);
  const href = web(job.url);
  return (
    <li class="job">
      <b>{`${job.company} — ${job.title}`}</b>
      <p class="meta muted">{`${job.status}${appliedOn(job.applied_at)}`}</p>
      <div class="card-row">
        {href && <a class="link" href={href} target="_blank" rel="noopener noreferrer">Open posting</a>}
        <Button kind="ghost" icon="file" onClick={() => conn.send({ kind: "docs_load", pin: job.id })}>Documents</Button>
      </div>
      {(open || moves.length > 0) && (
        <div class="job-actions card-row">
          {open && <Button kind="secondary" disabled={busy} onClick={markApplied}>Mark applied</Button>}
          {moves.map((to) => <Button kind="secondary" disabled={busy} onClick={() => update({ status: to })}>{cap(to)}</Button>)}
        </div>
      )}
      <textarea class="note-box" rows={2} placeholder="Add a note" aria-label="Note" value={note} disabled={busy}
        onInput={(e) => { const v = (e.currentTarget as HTMLTextAreaElement).value; setNote(v); drafts.set(job.id, v); }} />
      <Button kind="ghost" disabled={busy} onClick={() => {
        const text = note.trim();
        if (text) update({ note: text });
      }}>Add note</Button>
      {failed && <p class="error">{failed}</p>}
    </li>
  );
}

export function JobsView({ conn }: { conn: PanelConnection }) {
  const [rows, setRows] = useState<JobRow[] | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [busy, setBusy] = useState<Set<number>>(new Set());
  const [failed, setFailed] = useState<Map<number, string>>(new Map());
  const [text, setText] = useState("");
  const [status, setStatus] = useState("all");
  const [live] = useState({ on: true });

  const load = () => {
    setError(undefined);
    conn.call((rid) => ({ kind: "jobs_load", rid })).then((r) => { if (live.on) setRows(rowsOf(r)); },
      (e: Error) => { if (live.on) { setRows(undefined); setError(e.message); } });
  };
  useEffect(() => { load(); return () => { live.on = false; }; }, []);

  const start = (id: number) => {
    setBusy((b) => new Set(b).add(id));
    setFailed((f) => { const n = new Map(f); n.delete(id); return n; });
  };
  const end = (id: number, why?: string) => {
    if (!live.on) return;
    setBusy((b) => { const n = new Set(b); n.delete(id); return n; });
    if (why) setFailed((f) => new Map(f).set(id, why));
  };
  const update = (id: number, change: { status?: string; note?: string }) => {
    start(id);
    conn.call((rid) => ({ kind: "job_update", rid, job_id: id, ...change })).then(
      () => { if (change.note) drafts.delete(id); end(id); load(); },
      (e: Error) => end(id, e.message));
  };
  const markApplied = (job: JobRow) => {
    start(job.id);
    conn.call((rid) => ({ kind: "job_mark_applied", rid, job_id: job.id, key: job.key })).then((r) => {
      const { status: now, note } = (r ?? {}) as { status?: string; note?: string };
      end(job.id, now !== "applied" ? note ?? `the job is ${now ?? "unchanged"}` : undefined);
      load();
    }, (e: Error) => end(job.id, e.message));
  };

  if (error) {
    return (
      <div class="jobs-view">
        <p class="error">Couldn't load your jobs: {error}</p>
        <Button kind="secondary" onClick={load}>Try again</Button>
      </div>
    );
  }
  if (!rows) return <p class="muted">Loading your jobs…</p>;
  if (!rows.length) return <EmptyState title="Your jobs">No saved or applied jobs yet.</EmptyState>;
  const statuses = [...new Set(rows.map((j) => j.status))];
  const q = text.trim().toLowerCase();
  const shown = rows.filter((j) => (status === "all" || j.status === status)
    && (!q || `${j.company} ${j.title}`.toLowerCase().includes(q)));
  return (
    <div class="jobs-view">
      <div class="jobs-filters">
        <TextField label="Find a job" value={text} placeholder="Company or title" onInput={setText} />
        <label class="field"><span>Status</span>
          <select aria-label="Status" value={status} onChange={(e) => setStatus((e.currentTarget as HTMLSelectElement).value)}>
            <option value="all">All</option>
            {statuses.map((s) => <option value={s}>{cap(s)}</option>)}
          </select>
        </label>
      </div>
      {!shown.length ? <p class="muted">No job matches.</p> : (
        <ul class="jobs">
          {shown.map((j) => <Job key={j.id} job={j} busy={busy.has(j.id)} failed={failed.get(j.id)} conn={conn}
            update={(c) => update(j.id, c)} markApplied={() => markApplied(j)} />)}
        </ul>
      )}
    </div>
  );
}
