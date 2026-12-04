import { useState } from "preact/hooks";
import type { CoverView, PanelCommand } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { HELPER_OFF } from "../states";
import { Card } from "../../ui/components/Card";

/*
 * The job's cover letter (ported from panel/cover.ts): Write until there is a letter; then the letter, its word count
 * and what the form's field got (or why not), with Edit (a textarea and Save, which sends the user's own text),
 * Regenerate (not while a request is in flight) and, for a text field, Put in the form. A saved text stays as the
 * draft ("Saving…") until a push shows it as the letter; if the save fails, the draft comes back as an editor. The
 * letter comes from Claude and the user: it goes in as text. Drafts are kept per job across pushes and re-mounts.
 */

interface Draft { text: string; sending: boolean; started?: boolean }
const drafts = new Map<number, Draft>();

const kept = (s: string): string => s.replace(/\r\n?/g, "\n").split("\n").map((l) => l.trimEnd()).join("\n").trim();

function Failure({ c }: { c: CoverView }) {
  return <p class="error">{c.code === "usage_limit" ? `${c.error || "Claude usage limit reached"} — resets ${c.reset_at ?? "later"}`
    : c.error || "It failed"}</p>;
}

export function CoverCard({ c, tabId, jobId, send, offline }: {
  c: CoverView; tabId: number; jobId: number; send: (m: PanelCommand) => void; offline?: boolean;
}) {
  const claude = (busy: boolean) => (offline ? { disabled: true, title: HELPER_OFF } : { disabled: busy });
  const [, redraw] = useState(0);
  const again = () => redraw((n) => n + 1);
  const writing = c.state === "writing";
  let draft = drafts.get(jobId);
  if (draft?.sending && c.text !== undefined && kept(c.text) === kept(draft.text)) draft = undefined;   // saved
  else if (draft?.sending && (c.busy || writing)) draft.started = true;                                   // on its way
  else if (draft?.sending && draft.started && c.state === "failed") draft.sending = false;                // not saved
  if (!draft) drafts.delete(jobId);

  let body;
  if (draft && !draft.sending) {
    const d = draft;
    body = (
      <div class="cover-editor">
        <textarea aria-label="Your cover letter" rows={12} value={d.text}
          onInput={(e) => { d.text = (e.currentTarget as HTMLTextAreaElement).value; again(); }} />
        <div class="card-row">
          <Button kind="primary" disabled={!d.text.trim()} onClick={() => {
            if (!d.text.trim()) return;
            Object.assign(d, { sending: true, started: false });
            send({ kind: "cover_save", tabId, text: d.text });
            again();
          }}>Save</Button>
          <Button kind="ghost" onClick={() => { drafts.delete(jobId); again(); }}>Cancel</Button>
        </div>
      </div>
    );
  } else if (draft) {
    body = <><p class="muted">Saving your letter…</p><div class="letter">{draft.text}</div>{c.state === "failed" && <Failure c={c} />}</>;
  } else if (c.text !== undefined) {
    body = (
      <>
        {writing && <p class="muted">Writing the cover letter…</p>}
        {c.state === "failed" && <Failure c={c} />}
        <div class="letter">{c.text}</div>
        {c.words !== undefined && <p class="muted">{c.words} {c.words === 1 ? "word" : "words"}</p>}
        {c.delivered && <p class="muted">{c.delivered}</p>}
        {c.deliverError && <p class="error">{c.deliverError}</p>}
        <div class="card-row">
          <Button kind="ghost" disabled={writing} onClick={() => { drafts.set(jobId, { text: c.text ?? "", sending: false }); again(); }}>Edit</Button>
          <Button kind="ghost" {...claude(writing || !!c.busy)} onClick={() => send({ kind: "cover_regenerate", tabId })}>Regenerate</Button>
          {c.field && c.mode === "text" && (
            <Button kind="secondary" disabled={writing || !!c.busy} onClick={() => send({ kind: "cover_write", tabId })}>Put in the form</Button>
          )}
        </div>
      </>
    );
  } else {
    body = (
      <>
        {writing && <p class="muted">Writing the cover letter…</p>}
        {c.state === "failed" && <Failure c={c} />}
        {!writing && c.field && <p class="muted">{c.mode === "file" ? "The form takes a cover letter file." : "The form has a cover letter field."}</p>}
        <Button kind="primary" {...claude(writing || !!c.busy)} onClick={() => send({ kind: "cover_write", tabId })}>Write cover letter</Button>
      </>
    );
  }
  return <Card title="Cover letter" collapsible>{body}</Card>;
}
