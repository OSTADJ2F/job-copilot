/** The notices every view shows above it (spec §7.5): the helper is gone, Claude's usage limit paused automatic
 *  reading, the site is off, the tab is paused. */
import type { PanelPush } from "../shared/types";
import { Banner } from "../ui/components/Banner";
import { Button } from "../ui/components/Button";
import type { PanelConnection } from "./store";

/** The title of every control that needs the helper (Claude) while it is not connected. */
export const HELPER_OFF = "Helper not connected";

/** The time of day (with the weekday when it is not today) a pause ends, in the user's local time. */
export function localTime(until: number, now = Date.now()): string {
  const d = new Date(until);
  const sameDay = d.toDateString() === new Date(now).toDateString();
  return d.toLocaleString([], sameDay ? { hour: "numeric", minute: "2-digit" } : { weekday: "short", hour: "numeric", minute: "2-digit" });
}

export function Notices({ push, conn }: { push: PanelPush; conn: PanelConnection }) {
  const out = [];
  if (!push.connected) {
    out.push(<Banner tone="err">{HELPER_OFF} — run <code>jf helper-install</code>, then reload the extension. Scan,
      settings and the files already loaded still work.</Banner>);
  }
  if (push.pausedUntil !== undefined) {
    out.push(<Banner tone="warn">Claude usage limit reached — automatic reading paused until {localTime(push.pausedUntil)}.
      You can still ask for it.</Banner>);
  }
  const tabId = push.tabId;
  if (push.host && push.behaviour && !push.behaviour.enabled) {
    out.push(
      <Banner action={<Button kind="primary"
        onClick={() => conn.send({ kind: "settings_patch", patch: { scope: "preset", host: push.host, preset: "manual" } })}>
        Turn on for this site</Button>}>
        Job Copilot is off on {push.host}
      </Banner>,
    );
  } else if (push.paused && tabId !== undefined) {
    out.push(
      <Banner tone="warn" action={<Button kind="primary" onClick={() => conn.send({ kind: "cmd", tabId, action: "unpause_tab" })}>
        Resume</Button>}>
        Paused on this tab — nothing is read or filled until you resume.
      </Banner>,
    );
  }
  return out.length ? <>{out}</> : null;
}
