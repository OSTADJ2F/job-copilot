import type { Digest, PanelPush, TabError, TabState } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { Card } from "../../ui/components/Card";
import type { PanelConnection } from "../store";

const joined = (parts: unknown[], sep: string): string =>
  parts.filter((p) => p !== null && p !== undefined && String(p).trim() !== "").map(String).join(sep);

function years(y: Digest["years_required"]): string {
  if (y === null || y === undefined || y === "") return "";
  return typeof y === "number" || /^\d+$/.test(String(y)) ? `${y}+ yrs` : String(y);
}

export function errorText(e: TabError): string {
  if (e.code === "usage_limit") return `Claude usage limit reached — resets ${e.reset_at ?? "later"}`;
  return e.message;
}

/** Whether the card offers Read this posting: nothing is being read or shown for the page. */
export const offersRead = (s: TabState | null): boolean =>
  !s || s.status === "error" || (s.status === "ready" && !s.result?.found);

function Line({ label, items }: { label: string; items?: string[] }) {
  const text = joined(items ?? [], "; ");
  return text ? <p class="digest-line"><b>{label}</b> {text}</p> : null;
}

/** The posting the page shows, as Claude read it (digest text is the page's: it goes in as text, never markup). */
export function PostingCard({ push, conn }: { push: PanelPush; conn: PanelConnection }) {
  const s = push.state, tabId = push.tabId;
  if (tabId === undefined || !push.host) return null;
  const read = push.connected && offersRead(s)
    ? <Button kind="secondary" onClick={() => conn.send({ kind: "read_posting", tabId })}>Read this posting</Button> : null;
  let body;
  if (!s) body = <p class="muted">No job posting detected on this page.</p>;
  else if (s.status === "reading") body = <p class="muted">Reading posting…</p>;
  else {
    const d = s.result?.digest;
    body = (
      <>
        {s.status === "ready" && (!s.result?.found || !d) && <p class="muted">No job posting found on this page.</p>}
        {s.status === "ready" && s.result?.found && d && (
          <div class="digest">
            <h3>{joined([d.title, d.company], " · ")}</h3>
            {d.one_liner && <p>{d.one_liner}</p>}
            {joined([d.location, d.work_mode, d.salary], " · ") && <p class="muted">{joined([d.location, d.work_mode, d.salary], " · ")}</p>}
            {joined([d.seniority, years(d.years_required), joined(d.stack ?? [], ", ")], " · ") &&
              <p class="muted">{joined([d.seniority, years(d.years_required), joined(d.stack ?? [], ", ")], " · ")}</p>}
            <Line label="Must:" items={d.must_have} />
            <Line label="Nice:" items={d.nice_to_have} />
            {joined([...(d.restrictions ?? []), ...(d.flags ?? [])], " · ") &&
              <p class="warn-text">⚠ {joined([...(d.restrictions ?? []), ...(d.flags ?? [])], " · ")}</p>}
            <Button kind="primary" disabled={!!(s.saved || s.saving)} onClick={() => conn.send({ kind: "save", key: s.result!.key })}>
              {s.saved ? "Saved" : s.saving ? "Saving…" : "Save"}</Button>
          </div>
        )}
        {s.error && s.error.code !== "helper_disconnected" && <p class="error">{errorText(s.error)}</p>}
      </>
    );
  }
  const reading = s?.status === "reading" || (s?.status === "ready" && s.result?.found);
  return (
    <Card title="Posting" collapsible startOpen={!!reading || !push.form?.found} actions={read}>
      {body}
    </Card>
  );
}
