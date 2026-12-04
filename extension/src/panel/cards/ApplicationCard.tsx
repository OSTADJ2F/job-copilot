import { APPLIED_STATUSES, OPEN_STATUSES } from "../../shared/status";
import type { AppJob, PanelCommand, RecordView } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { Card } from "../../ui/components/Card";

/** The job's application record (ported from panel/record.ts): "Applied ✓" once it is applied or later, else Mark
 *  applied (only while the job is saved or applying), with why a job was left as it is or why recording failed. */
export function ApplicationCard({ job, rec, tabId, send }: { job: AppJob; rec?: RecordView; tabId: number; send: (c: PanelCommand) => void }) {
  const applied = rec?.applied || APPLIED_STATUSES.includes(job.status ?? "");
  return (
    <Card title="Application" collapsible>
      {applied ? <p class="applied">Applied ✓</p> : (
        <>
          {rec?.checking && <p class="muted">Checking whether the application went through…</p>}
          {rec?.note && <p class="muted">{rec.note}</p>}
          {rec?.error && <p class="error">Couldn't record the application: {rec.error}</p>}
          {OPEN_STATUSES.includes(job.status ?? "") && !rec?.note && (
            <Button kind="secondary" disabled={!!rec?.marking} onClick={() => send({ kind: "mark_applied", tabId, job_id: job.job_id })}>
              {rec?.marking ? "Marking…" : "Mark applied"}</Button>
          )}
          {!OPEN_STATUSES.includes(job.status ?? "") && !rec?.note && !rec?.error && !rec?.checking &&
            <p class="muted">This job is {job.status ?? "not open"}.</p>}
        </>
      )}
    </Card>
  );
}
