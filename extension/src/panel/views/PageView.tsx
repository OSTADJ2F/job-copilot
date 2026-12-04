import type { PanelPush } from "../../shared/types";
import { Banner } from "../../ui/components/Banner";
import { EmptyState } from "../../ui/components/EmptyState";
import { ActivityCard } from "../cards/ActivityCard";
import { ApplicationCard } from "../cards/ApplicationCard";
import { CoverCard } from "../cards/CoverCard";
import { FormCard } from "../cards/FormCard";
import { PostingCard } from "../cards/PostingCard";
import { ResumeCard } from "../cards/ResumeCard";
import type { PanelConnection } from "../store";

/** The time of day (with the weekday when it is not today) a pause ends, in the user's local time. */
export function localTime(until: number, now = Date.now()): string {
  const d = new Date(until);
  const sameDay = d.toDateString() === new Date(now).toDateString();
  return d.toLocaleString([], sameDay ? { hour: "numeric", minute: "2-digit" } : { weekday: "short", hour: "numeric", minute: "2-digit" });
}

/** This page: the form, the posting, the job's résumé, cover letter and application, and what was done here. */
export function PageView({ push, conn }: { push: PanelPush; conn: PanelConnection }) {
  if (push.tabId === undefined || !push.host) {
    return <EmptyState title="Open a job posting">Job Copilot works on web pages: a posting, or an application form.</EmptyState>;
  }
  const send = conn.send;
  const a = push.app, job = a?.job, tabId = push.tabId;
  return (
    <div class="page-view">
      {push.pausedUntil !== undefined && (
        <Banner tone="warn">Claude usage limit reached — automatic reading paused until {localTime(push.pausedUntil)}</Banner>
      )}
      {push.app?.notice && <Banner>{push.app.notice}</Banner>}
      <FormCard push={push} send={send} />
      <PostingCard push={push} conn={conn} />
      {a && job && a.resume && <ResumeCard r={a.resume} tabId={tabId} jobId={job.job_id} send={send} />}
      {a && job && a.cover && <CoverCard c={a.cover} tabId={tabId} jobId={job.job_id} send={send} />}
      {a && job && <ApplicationCard job={job} rec={a.record} tabId={tabId} send={send} />}
      <ActivityCard lines={push.activity ?? []} />
    </div>
  );
}
