import type { ActivityLine } from "../../shared/types";
import { Card } from "../../ui/components/Card";

const time = (at: number): string => new Date(at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/** What the extension did on this tab, newest first: when, what, and why. */
export function ActivityCard({ lines }: { lines: ActivityLine[] }) {
  return (
    <Card title="Activity" collapsible startOpen={false}>
      {!lines.length ? <p class="muted">Nothing done on this tab yet.</p> : (
        <ol class="activity">
          {lines.map((l) => (
            <li><time class="muted" dateTime={new Date(l.at).toISOString()}>{time(l.at)}</time>{" "}
              <span class="what">{l.text}</span> <span class="muted">— {l.why}</span></li>
          ))}
        </ol>
      )}
    </Card>
  );
}
