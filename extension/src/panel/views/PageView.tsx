import type { PanelPush } from "../../shared/types";
import { Banner } from "../../ui/components/Banner";
import { EmptyState } from "../../ui/components/EmptyState";
import { FormCard } from "../cards/FormCard";
import { PostingCard } from "../cards/PostingCard";
import type { PanelConnection } from "../store";

/** The time of day (with the weekday when it is not today) a pause ends, in the user's local time. */
export function localTime(until: number, now = Date.now()): string {
  const d = new Date(until);
  const sameDay = d.toDateString() === new Date(now).toDateString();
  return d.toLocaleString([], sameDay ? { hour: "numeric", minute: "2-digit" } : { weekday: "short", hour: "numeric", minute: "2-digit" });
}

/** This page: the posting, the form, and (Task 22) the résumé, cover letter, application and activity. */
export function PageView({ push, conn }: { push: PanelPush; conn: PanelConnection }) {
  if (push.tabId === undefined || !push.host) {
    return <EmptyState title="Open a job posting">Job Copilot works on web pages: a posting, or an application form.</EmptyState>;
  }
  const send = conn.send;
  return (
    <div class="page-view">
      {push.pausedUntil !== undefined && (
        <Banner tone="warn">Claude usage limit reached — automatic reading paused until {localTime(push.pausedUntil)}</Banner>
      )}
      {push.app?.notice && <Banner>{push.app.notice}</Banner>}
      <FormCard push={push} send={send} />
      <PostingCard push={push} conn={conn} />
    </div>
  );
}
