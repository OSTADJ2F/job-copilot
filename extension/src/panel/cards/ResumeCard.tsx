import { useState } from "preact/hooks";
import type { PanelCommand, ResumeView } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { HELPER_OFF } from "../states";
import { Card } from "../../ui/components/Card";

/*
 * The job's tailored résumé (ported from panel/resume.ts): Tailor now before any run; progress while it is made (on
 * Workday's "Autofill with Resume" step, a request to wait for it); why it failed, with Retry and Use original
 * résumé; else "N changes" with Compare, which lists each edit as old → new with its reason and Revert (reverted
 * ones greyed). Then what the page's résumé field got. The file itself is in the Documents dock. Résumé text and
 * errors come from the user's file, Claude and the helper: they go in as text. Which jobs have Compare open is kept
 * across re-mounts.
 */

const open = new Set<number>();

function Failure({ r }: { r: ResumeView }) {
  if (r.state === "interrupted") return <p class="error">Tailoring stopped before it finished.</p>;
  if (r.code === "usage_limit") return <p class="error">{r.error || "Claude usage limit reached"} — resets {r.reset_at ?? "later"}</p>;
  if (r.code === "stale_map") return <p class="error">Your résumé map is out of date — run <code>jf resume-map</code>, then Retry.</p>;
  return <p class="error">{r.error || "Tailoring failed"}</p>;
}

function Edits({ r, tabId, send }: { r: ResumeView; tabId: number; send: (c: PanelCommand) => void }) {
  if (!r.edits) return <p class="muted">Loading the changes…</p>;
  if (!r.edits.length) return <p class="muted">No changes: this is your original résumé.</p>;
  return (
    <ul class="edits">
      {r.edits.map((e) => (
        <li class={e.reverted ? "reverted" : ""}>
          <span class="old">{e.old}</span> → <span class="new">{e.new}</span>
          {e.reason && <span class="muted"> — {e.reason}</span>}
          {e.reverted ? <span class="muted"> (reverted)</span> : (
            <> <Button kind="ghost" disabled={!!r.reverting} onClick={() => send({ kind: "resume_revert", tabId, block_id: e.block_id })}>
              {r.reverting === e.block_id ? "Reverting…" : "Revert"}</Button></>
          )}
          {r.revertError?.block_id === e.block_id && <p class="error">{r.revertError.message}</p>}
        </li>
      ))}
    </ul>
  );
}

export function ResumeCard({ r, tabId, jobId, send, offline }: {
  r: ResumeView; tabId: number; jobId: number; send: (c: PanelCommand) => void; offline?: boolean;
}) {
  const off = offline ? { disabled: true, title: HELPER_OFF } : {};
  const [, redraw] = useState(0);
  const failed = r.state === "failed" || r.state === "interrupted";
  const original = <Button kind={failed ? "secondary" : "ghost"} onClick={() => send({ kind: "resume_original", tabId })}>Use original résumé</Button>;
  const compare = open.has(jobId);
  let body;
  if (r.state === "none") {
    body = <div class="card-row"><span class="muted grow">Not tailored yet</span>
      <Button kind="primary" {...off} onClick={() => send({ kind: "resume_retry", tabId })}>Tailor now</Button></div>;
  } else if (r.state === "running") {
    body = <p class="muted">{r.autofillStep ? "Wait for the tailored résumé before continuing" : "Tailored résumé in progress…"}</p>;
  } else if (failed) {
    body = <><Failure r={r} /><div class="card-row">
      <Button kind="primary" {...off} onClick={() => send({ kind: "resume_retry", tabId })}>Retry</Button>{original}</div></>;
  } else {
    body = (
      <>
        <div class="card-row">
          <span class="grow">{r.changes} {r.changes === 1 ? "change" : "changes"}</span>
          <Button kind="ghost" onClick={() => {
            if (compare) open.delete(jobId); else { open.add(jobId); send({ kind: "resume_compare", tabId }); }
            redraw((n) => n + 1);
          }}>{compare ? "Hide" : "Compare"}</Button>
        </div>
        {compare && <Edits r={r} tabId={tabId} send={send} />}
      </>
    );
  }
  const parser = r.parserChanged?.length ?? 0;
  return (
    <Card title="Résumé" collapsible>
      {parser > 0 && (
        <div class="parser-banner" role="status">
          <p>{`The site changed ${parser} ${parser === 1 ? "field" : "fields"} after reading your résumé`}</p>
          <div class="card-row">
            <Button kind="primary" onClick={() => send({ kind: "restore_mine", tabId })}>Restore mine</Button>
            <Button kind="ghost" onClick={() => send({ kind: "keep_sites", tabId })}>Keep the site's</Button>
          </div>
        </div>
      )}
      {body}
      {r.attaching ? <p class="muted">Attaching the résumé…</p>
        : r.attached ? <p class="muted">{r.original ? "Attached your original résumé" : `Attached ${r.attached}`}</p>
        : r.removed ? <p class="error">This site removed the file; attach it yourself</p> : null}
      {r.otherJob && <p class="error">The résumé field holds the résumé tailored for another job</p>}
      {r.attachError && !r.attaching && <p class="error">Couldn't attach it: {r.attachError}</p>}
      {!failed && r.state !== "none" && <div class="card-row">{original}</div>}
    </Card>
  );
}
