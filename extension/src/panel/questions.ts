import type { AppQuestion, PanelCommand } from "../shared/types";

/*
 * The controls that answer a question. Options become buttons (5 or fewer; a click answers) or a <select>
 * (more); a checkbox group gets checkboxes; anything else is text (a <textarea> for a textarea field).
 * Question and option text come from web pages: everything goes in through textContent or `value`.
 * The panel re-renders on every push, so what the user typed is kept per question in `drafts`.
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
  return { kind: "answer", tabId, field_id: q.id, question: q.question, answer, options: q.options ?? [] };
}

const drafts = new Map<string, Answer>();
const draftKey = (q: AppQuestion): string => `${q.id}\n${q.question}`;

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** One question with its controls; `submit` gets the answer (never empty). */
export function questionForm(q: AppQuestion, submit: (answer: Answer) => void): HTMLElement {
  const box = el("div", "question");
  const key = draftKey(q);
  const options = q.options ?? [];
  const control = controlFor(q);
  const save = el("button", "save", "Save");
  const send = (answer: Answer): void => { drafts.delete(key); submit(answer); };
  const draft = drafts.get(key);

  if (control === "buttons") {
    const row = el("div", "options");
    for (const o of options) {
      const b = el("button", "option", o);
      b.addEventListener("click", () => send(o));
      row.append(b);
    }
    box.append(row);
    return box;
  }

  if (control === "checks") {
    const picked = new Set(Array.isArray(draft) ? draft : []);
    const boxes = options.map((o) => {
      const label = el("label", "check");
      const c = el("input");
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
    return box;
  }

  let raw: () => string;
  if (control === "select") {
    const s = el("select");
    s.append(new Option("Choose…", ""), ...options.map((o) => new Option(o, o)));
    s.value = typeof draft === "string" ? draft : "";
    if (s.value !== (typeof draft === "string" ? draft : "")) s.value = "";
    raw = () => s.value;
    s.addEventListener("change", () => update());
    box.append(s);
  } else {
    const i: HTMLInputElement | HTMLTextAreaElement = control === "textarea" ? el("textarea") : el("input");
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
  return box;
}
