import type { AppQuestion, AppView, PanelCommand } from "../shared/types";

/*
 * The question list and the controls that answer a question. Options become buttons (5 or fewer; a click
 * answers) or a <select> (more); a checkbox group gets checkboxes; anything else is text (a <textarea> for a
 * textarea field). Question and option text come from web pages: everything goes in through textContent or
 * `value`. The panel re-renders on every push, so what the user typed is kept per question in `drafts`, and
 * the focused control is found again by its question and role (`focusOf`, `refocus`), never by position.
 * A question whose answer is being saved (`busy`) has its controls disabled.
 */

export type Control = "buttons" | "select" | "checks" | "textarea" | "input";
export type Answer = string | string[];
/** The control holding focus: the question's field ID, its role in the question, and the caret. */
export interface Focus { q: string; role: string; caret: number | null; }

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
const draftKey = (q: AppQuestion): string => `${q.id}\n${q.question}`;

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** Marks a control with its question and role, so focus can be restored after a re-render. */
function tag<T extends HTMLElement>(e: T, q: AppQuestion, role: string): T {
  e.dataset.jcq = q.id;
  e.dataset.jcr = role;
  return e;
}

/** One question's controls; `submit` gets the answer (never empty). With `busy` they are all disabled; they
 *  also lock as soon as an answer is sent, so a double click answers once. */
export function questionForm(q: AppQuestion, submit: (answer: Answer) => void, busy = false): HTMLElement {
  const box = el("div", "question");
  const key = draftKey(q);
  const options = q.options ?? [];
  const control = controlFor(q);
  const save = tag(el("button", "save", "Save"), q, "save");
  let sent = busy;
  const lock = (): void => { sent = true; for (const c of box.querySelectorAll<HTMLButtonElement>("button, input, select, textarea")) c.disabled = true; };
  // The draft stays until the question goes: a failed save keeps the text.
  const send = (answer: Answer): void => { if (sent) return; lock(); submit(answer); };
  const draft = drafts.get(key);

  if (control === "buttons") {
    const row = el("div", "options");
    for (const o of options) {
      const b = tag(el("button", "option", o), q, `option:${o}`);
      b.addEventListener("click", () => send(o));
      row.append(b);
    }
    box.append(row);
    if (busy) lock();
    return box;
  }

  if (control === "checks") {
    const picked = new Set(Array.isArray(draft) ? draft : []);
    const boxes = options.map((o) => {
      const label = el("label", "check");
      const c = tag(el("input"), q, `check:${o}`);
      c.type = "checkbox";
      c.checked = picked.has(o);
      label.append(c, " ", el("span", "", o));
      return { o, c, label };
    });
    const chosen = (): string[] => boxes.filter((b) => b.c.checked).map((b) => b.o);
    const sync = (): void => { save.disabled = !chosen().length; if (chosen().length) drafts.set(key, chosen()); else drafts.delete(key); };
    for (const b of boxes) b.c.addEventListener("change", sync);
    save.addEventListener("click", () => { if (chosen().length) send(chosen()); });
    box.append(...boxes.map((b) => b.label), save);
    sync();
    if (busy) lock();
    return box;
  }

  let raw: () => string;
  if (control === "select") {
    const s = tag(el("select"), q, "select");
    s.append(new Option("Choose…", ""), ...options.map((o) => new Option(o, o)));
    s.value = typeof draft === "string" ? draft : "";
    if (s.value !== (typeof draft === "string" ? draft : "")) s.value = "";
    raw = () => s.value;
    s.addEventListener("change", () => update());
    box.append(s);
  } else {
    const i: HTMLInputElement | HTMLTextAreaElement = tag(control === "textarea" ? el("textarea") : el("input"), q, "text");
    if (i instanceof HTMLInputElement) i.type = "text";
    i.value = typeof draft === "string" ? draft : "";
    raw = () => i.value;
    i.addEventListener("input", () => update());
    if (i instanceof HTMLInputElement) i.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    box.append(i);
  }
  const update = (): void => {
    save.disabled = !raw().trim();
    if (raw().trim()) drafts.set(key, raw()); else drafts.delete(key);   // the draft keeps the text as typed
  };
  const go = (): void => { const a = raw().trim(); if (a) send(a); };
  save.addEventListener("click", go);
  box.append(save);
  update();
  if (busy) lock();
  return box;
}

/** The "Questions for you" section: each question, a link that scrolls the page to its field, and its controls.
 *  Null when there are none. */
export function questionList(
  a: Pick<AppView, "questions" | "answering">,
  onAnswer: (q: AppQuestion, answer: Answer) => void,
  onScroll: (q: AppQuestion) => void,
): HTMLElement | null {
  if (!a.questions.length) return null;
  const live = new Set(a.questions.map(draftKey));
  for (const k of drafts.keys()) if (!live.has(k)) drafts.delete(k);   // answered or gone: its draft goes too
  const ul = el("ul");
  for (const q of a.questions) {
    const li = el("li");
    li.append(el("span", "", q.question), " ");
    const go = el("button", "link", "scroll to field");
    go.addEventListener("click", () => onScroll(q));
    li.append(go, questionForm(q, (answer) => onAnswer(q, answer), !!a.answering?.includes(q.id)));
    ul.append(li);
  }
  const box = el("section", "questions");
  box.append(el("h2", "", "Questions for you"), ul);
  return box;
}

/** Which of the question controls under `root` holds focus, if any. */
export function focusOf(root: ParentNode, active: Element | null): Focus | null {
  const e = active as HTMLInputElement | null;
  if (!e?.dataset?.jcq || !root.contains(e)) return null;
  return { q: e.dataset.jcq, role: e.dataset.jcr ?? "", caret: typeof e.selectionStart === "number" ? e.selectionStart : null };
}

/** Focuses the same control (same question, same role) after a re-render; false when it is gone or disabled. */
export function refocus(root: ParentNode, f: Focus): boolean {
  for (const e of root.querySelectorAll<HTMLInputElement>("[data-jcq]")) {
    if (e.dataset.jcq !== f.q || e.dataset.jcr !== f.role || e.disabled) continue;
    e.focus();
    if (f.caret !== null && typeof e.setSelectionRange === "function" && e.type !== "checkbox") {
      try { e.setSelectionRange(f.caret, f.caret); } catch { /* not a text control */ }
    }
    return true;
  }
  return false;
}
