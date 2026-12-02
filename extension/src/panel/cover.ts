import type { CoverView, PanelCommand } from "../shared/types";

/*
 * The panel's cover letter section: Write cover letter until there is a letter; then the letter, its word count, and
 * what the form's cover letter field got (or why not), with Edit (a textarea and Save, which sends the user's own
 * text) and Regenerate. A failure is shown plainly, "couldn't write a cover letter without unsupported claims"
 * included. The letter comes from Claude and the user: everything goes in through textContent. The text being edited
 * is kept here across re-renders (every push rebuilds the panel), and its textarea carries data-jcq so questions.ts's
 * focus handling keeps the caret in it.
 */

const drafts = new Map<number, string>();   // per job: the text being edited

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function button(text: string, cls: string, onClick: () => void): HTMLButtonElement {
  const b = el("button", cls, text);
  b.addEventListener("click", onClick);
  return b;
}

function failure(c: CoverView): HTMLElement {
  const p = el("p", "error");
  p.textContent = c.code === "usage_limit"
    ? `Cover letter: ${c.error || "Claude usage limit reached"} — resets ${c.reset_at ?? "later"}`
    : `Cover letter: ${c.error || "it failed"}`;
  return p;
}

function editor(c: CoverView, tabId: number, jobId: number, send: (m: PanelCommand) => void, show: () => void): HTMLElement {
  const box = el("div", "editor");
  const area = el("textarea");
  area.rows = 12;
  area.style.width = "100%";
  area.value = drafts.get(jobId) ?? c.text ?? "";
  area.dataset.jcq = `cover:${jobId}`;
  area.dataset.jcr = "text";
  const saveBtn = button("Save", "save", () => {
    const text = area.value.trim();
    if (!text) return;
    drafts.delete(jobId);
    send({ kind: "cover_save", tabId, text });
    show();
  });
  const update = (): void => {
    drafts.set(jobId, area.value);
    saveBtn.disabled = !area.value.trim();
  };
  area.addEventListener("input", update);
  update();
  const actions = el("div", "actions");
  actions.append(saveBtn, button("Cancel", "link", () => { drafts.delete(jobId); show(); }));
  box.append(area, actions);
  return box;
}

/** The section for the job's cover letter. `send` goes to the background. */
export function coverSection(c: CoverView, tabId: number, jobId: number, send: (m: PanelCommand) => void): HTMLElement {
  const box = el("section", "cover");
  box.append(el("h2", "", "Cover letter"));
  const writing = c.state === "writing";
  const body = el("div");
  box.append(body);
  const show = (): void => {
    if (drafts.has(jobId) && c.text !== undefined && !writing) {
      body.replaceChildren(editor(c, tabId, jobId, send, show));
      return;
    }
    const out: HTMLElement[] = [];
    if (writing) out.push(el("p", "status", "Writing the cover letter…"));
    if (c.state === "failed") out.push(failure(c));
    if (c.text !== undefined) {
      out.push(el("div", "letter", c.text));
      if (c.words !== undefined) out.push(el("p", "note", `${c.words} ${c.words === 1 ? "word" : "words"}`));
      if (c.delivered) out.push(el("p", "note", c.delivered));
      if (c.deliverError) out.push(el("p", "error", c.deliverError));
      const actions = el("div", "actions");
      const edit = button("Edit", "link", () => { drafts.set(jobId, c.text ?? ""); show(); });
      const again = button("Regenerate", "link", () => send({ kind: "cover_regenerate", tabId }));
      edit.disabled = again.disabled = writing;
      actions.append(edit, again);
      out.push(actions);
    } else {
      const write = button("Write cover letter", "save", () => send({ kind: "cover_write", tabId }));
      write.disabled = writing;
      if (!writing && c.field) out.push(el("p", "note", c.mode === "file" ? "The form takes a cover letter file." : "The form has a cover letter field."));
      out.push(write);
    }
    body.replaceChildren(...out);
  };
  show();
  return box;
}
