import { useEffect, useRef, useState } from "preact/hooks";
import type { AppQuestion, PanelCommand } from "../../shared/types";

/*
 * A question the plan could not answer, answered here (or on the page). Options become buttons (5 or fewer; a click
 * answers) or a select (more); a checkbox group gets checkboxes; anything else is text (a textarea for a textarea
 * field). Question and option text come from web pages: they go in as text. What the user typed is kept per question
 * across pushes and re-mounts (`drafts`) until the question goes. A question being saved (`busy`), or just answered,
 * has its controls disabled, so a double click answers once.
 */

export type Control = "buttons" | "select" | "checks" | "textarea" | "input";
export type Answer = string | string[];

const MAX_BUTTONS = 5;
const CHOOSING = new Set(["select", "radio", "combobox"]);

export function controlFor(q: Pick<AppQuestion, "kind" | "options">): Control {
  const n = q.options?.length ?? 0;
  if (q.kind === "checkbox_group" && n) return "checks";
  if (CHOOSING.has(q.kind) && n) return n <= MAX_BUTTONS ? "buttons" : "select";
  return q.kind === "textarea" ? "textarea" : "input";
}

export function answerMessage(tabId: number, q: AppQuestion, answer: Answer): PanelCommand {
  return { kind: "answer", tabId, field_id: q.id, field_kind: q.kind, question: q.question, answer, options: q.options ?? [] };
}

const drafts = new Map<string, Answer>();
export const draftKey = (q: Pick<AppQuestion, "id" | "question">): string => `${q.id}\n${q.question}`;
/** Drops the drafts of questions no longer asked. */
export function keepDrafts(live: Set<string>): void {
  for (const k of drafts.keys()) if (!live.has(k)) drafts.delete(k);
}

export function QuestionControls({ q, busy, submit }: { q: AppQuestion; busy: boolean; submit: (a: Answer) => void }) {
  const key = draftKey(q);
  const [draft, setDraftState] = useState<Answer | undefined>(drafts.get(key));
  const [sent, setSent] = useState(false);
  const lock = useRef(false);
  useEffect(() => { if (!busy) { lock.current = false; setSent(false); } }, [busy]);
  const off = busy || sent;
  const setDraft = (a: Answer | undefined) => {
    setDraftState(a);
    if (a === undefined || (Array.isArray(a) ? !a.length : !a.trim())) drafts.delete(key); else drafts.set(key, a);
  };
  const send = (a: Answer) => { if (lock.current || off) return; lock.current = true; setSent(true); submit(a); };
  const options = q.options ?? [];
  const control = controlFor(q);
  if (control === "buttons") {
    return <div class="options">{options.map((o) => (
      <button type="button" class="btn btn-secondary option" disabled={off} onClick={() => send(o)}>{o}</button>
    ))}</div>;
  }
  if (control === "checks") {
    const picked = Array.isArray(draft) ? draft : [];
    const chosen = options.filter((o) => picked.includes(o));
    return (
      <div class="checks">
        {options.map((o) => (
          <label class="checkbox"><input type="checkbox" disabled={off} checked={picked.includes(o)}
            onChange={(e) => {
              const on = (e.currentTarget as HTMLInputElement).checked;
              setDraft(options.filter((x) => x === o ? on : picked.includes(x)));
            }} /><span>{o}</span></label>
        ))}
        <button type="button" class="btn btn-primary" disabled={off || !chosen.length} onClick={() => send(chosen)}>Save</button>
      </div>
    );
  }
  const text = typeof draft === "string" ? draft : "";
  const go = () => { const a = text.trim(); if (a) send(a); };
  return (
    <div class="answer">
      {control === "select" ? (
        <select aria-label={q.question} disabled={off} value={options.includes(text) ? text : ""}
          onChange={(e) => setDraft((e.currentTarget as HTMLSelectElement).value)}>
          <option value="">Choose…</option>
          {options.map((o) => <option value={o}>{o}</option>)}
        </select>
      ) : control === "textarea" ? (
        <textarea aria-label={q.question} disabled={off} value={text}
          onInput={(e) => setDraft((e.currentTarget as HTMLTextAreaElement).value)} />
      ) : (
        <input type="text" aria-label={q.question} disabled={off} value={text}
          onInput={(e) => setDraft((e.currentTarget as HTMLInputElement).value)}
          onKeyDown={(e) => { if (e.key === "Enter") go(); }} />
      )}
      <button type="button" class="btn btn-primary" disabled={off || !text.trim()} onClick={go}>Save</button>
    </div>
  );
}

/** A question's row: its text, a link to its field, and its controls. */
export function QuestionRow({ q, tabId, busy, send }: { q: AppQuestion; tabId: number; busy: boolean; send: (c: PanelCommand) => void }) {
  return (
    <div class="question-row" role="group" aria-label={q.question}>
      <div class="question-head">
        <span class="q-mark" aria-hidden="true">?</span>
        <span class="grow">{q.question}</span>
        <button type="button" class="btn btn-ghost" onClick={() => send({ kind: "scroll_to", tabId, frame: q.frame, id: q.id })}>
          Scroll to field</button>
      </div>
      <QuestionControls q={q} busy={busy} submit={(a) => send(answerMessage(tabId, q, a))} />
    </div>
  );
}
