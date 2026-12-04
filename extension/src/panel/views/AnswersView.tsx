/** The Answers view (spec §7.3): the answers bank made visible — every saved answer (the question as stored, the answer,
 *  its kind, scope and source), a search, Edit and Delete (which asks first) — and the questions with a rule, each with
 *  Remove. Answers come from the helper and may hold text from web pages: Preact renders them as text. */
import { useEffect, useState } from "preact/hooks";
import type { AnswerRow, AnswerValue, PanelPush } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { EmptyState } from "../../ui/components/EmptyState";
import { TextField } from "../../ui/components/TextField";
import { RuleList } from "../settings/RuleList";
import type { PanelConnection } from "../store";

const KIND: Record<string, string> = { factual: "Fact", freetext: "Written answer", eeo: "Equal opportunity", consent: "Consent" };
const SOURCE: Record<string, string> = { user: "you", profile: "your profile", "model-approved": "approved by you", inferred: "inferred" };
const scopeText = (s: string): string => s === "global" ? "every company" : s.startsWith("company:") ? `only for ${s.slice(8)}` : s;
const valueText = (v: AnswerValue): string => typeof v === "boolean" ? (v ? "Yes" : "No") : Array.isArray(v) ? v.join(", ") : v;
const rowsOf = (r: unknown): AnswerRow[] =>
  (Array.isArray((r as { answers?: unknown })?.answers) ? (r as { answers: AnswerRow[] }).answers : []);
const same = (a: AnswerRow, b: AnswerRow): boolean => a.q === b.q && a.scope === b.scope;

/** What the edit box holds, and the answer it saves (null: nothing to save). */
function draftOf(v: AnswerValue): string { return typeof v === "boolean" ? (v ? "yes" : "no") : Array.isArray(v) ? v.join("\n") : v; }
function valueOf(old: AnswerValue, draft: string): AnswerValue | null {
  if (typeof old === "boolean") return draft === "yes";
  if (Array.isArray(old)) { const list = draft.split("\n").map((x) => x.trim()).filter(Boolean); return list.length ? list : null; }
  return draft.trim() || null;
}

function Answer({ a, conn, saved, deleted }: {
  a: AnswerRow; conn: PanelConnection; saved: (row: AnswerRow) => void; deleted: () => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);   // null: not editing
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const next = draft === null ? null : valueOf(a.answer, draft);
  const save = () => {
    if (next === null) return;
    setBusy(true); setError(undefined);
    conn.call((rid) => ({ kind: "answer_update", rid, q: a.q, scope: a.scope, answer: next })).then(
      (row) => { setBusy(false); setDraft(null); saved((row as AnswerRow | null) ?? { ...a, answer: next, source: "user" }); },
      (e: Error) => { setBusy(false); setError(`Couldn't save: ${e.message}`); });
  };
  const remove = () => {
    setBusy(true); setError(undefined);
    conn.call((rid) => ({ kind: "answer_delete", rid, q: a.q, scope: a.scope })).then(
      () => { setBusy(false); deleted(); },
      (e: Error) => { setBusy(false); setConfirming(false); setError(`Couldn't delete: ${e.message}`); });
  };
  return (
    <li class="answer">
      <b class="answer-q">{a.q}</b>
      {draft === null ? <p class="answer-value">{valueText(a.answer)}</p>
        : typeof a.answer === "boolean" ? (
          <select aria-label="Answer" value={draft} disabled={busy} onChange={(e) => setDraft((e.currentTarget as HTMLSelectElement).value)}>
            <option value="yes">Yes</option><option value="no">No</option>
          </select>
        ) : (
          <textarea class="answer-box" aria-label="Answer" rows={Array.isArray(a.answer) ? 3 : 2} value={draft} disabled={busy}
            onInput={(e) => setDraft((e.currentTarget as HTMLTextAreaElement).value)} />
        )}
      <p class="answer-meta muted">{`${KIND[a.kind] ?? a.kind} · ${scopeText(a.scope)} · ${SOURCE[a.source] ?? a.source}`}</p>
      <div class="card-row">
        {draft !== null ? (
          <>
            <Button kind="primary" disabled={busy || next === null} onClick={save}>Save</Button>
            <Button kind="ghost" disabled={busy} onClick={() => { setDraft(null); setError(undefined); }}>Cancel</Button>
          </>
        ) : confirming ? (
          <>
            <span class="muted">Delete this answer? It can't be undone.</span>
            <Button kind="danger" disabled={busy} onClick={remove}>Delete for good</Button>
            <Button kind="ghost" disabled={busy} onClick={() => setConfirming(false)}>Keep it</Button>
          </>
        ) : (
          <>
            <Button kind="secondary" onClick={() => { setDraft(draftOf(a.answer)); setError(undefined); }}>Edit</Button>
            <Button kind="ghost" onClick={() => { setConfirming(true); setError(undefined); }}>Delete</Button>
          </>
        )}
      </div>
      {error && <p class="error">{error}</p>}
    </li>
  );
}

export function AnswersView({ push, conn }: { push: PanelPush; conn: PanelConnection }) {
  const [rows, setRows] = useState<AnswerRow[] | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [text, setText] = useState("");
  const [live] = useState({ on: true });
  const load = () => {
    setError(undefined);
    conn.call((rid) => ({ kind: "answers_load", rid })).then((r) => { if (live.on) setRows(rowsOf(r)); },
      (e: Error) => { if (live.on) { setRows(undefined); setError(e.message); } });
  };
  useEffect(() => { load(); return () => { live.on = false; }; }, []);

  const rules = (
    <section class="answers-rules" aria-label="Questions with a rule">
      <h2>Questions with a rule</h2>
      <RuleList rules={push.settings?.rules ?? []} send={conn.send} />
    </section>
  );
  let list;
  if (error) {
    list = (<><p class="error">Couldn't load your answers: {error}</p><Button kind="secondary" onClick={load}>Try again</Button></>);
  } else if (!rows) {
    list = <p class="muted">Loading your answers…</p>;
  } else if (!rows.length) {
    list = <EmptyState title="Your answers">No saved answers yet.</EmptyState>;
  } else {
    const q = text.trim().toLowerCase();
    const shown = rows.filter((a) => !q || `${a.q} ${valueText(a.answer)}`.toLowerCase().includes(q));
    list = (
      <>
        <TextField label="Find an answer" value={text} placeholder="Question or answer" onInput={setText} />
        {!shown.length ? <p class="muted">No answer matches.</p> : (
          <ul class="answers">
            {shown.map((a) => <Answer key={`${a.scope}\u0000${a.q}`} a={a} conn={conn}
              saved={(row) => setRows((rs) => rs?.map((x) => same(x, a) ? row : x))}
              deleted={() => setRows((rs) => rs?.filter((x) => !same(x, a)))} />)}
          </ul>
        )}
      </>
    );
  }
  return <div class="answers-view">{list}{rules}</div>;
}
