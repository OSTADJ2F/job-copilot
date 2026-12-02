import type { CoverView, PanelCommand } from "../shared/types";

/*
 * The panel's cover letter section: Write cover letter until there is a letter; then the letter, its word count, and
 * what the form's cover letter field got (or why not), with Edit (a textarea and Save, which sends the user's own
 * text) and Regenerate (not while a request is in flight). A failure is shown plainly, "couldn't write a cover
 * letter without unsupported claims" included. The letter comes from Claude and the user: everything goes in
 * through textContent.
 * The text being edited is kept here across re-renders (every push rebuilds the panel), and its textarea carries
 * data-jcq so questions.ts's focus handling keeps the caret in it. A saved text stays as the draft, shown as "Saving…",
 * until a push shows it as the letter (the background queues a Save that comes in during a request, and never drops
 * it); if the save fails, the draft comes back as an editor with the error.
 */

interface Draft { text: string; sending: boolean; started?: boolean }
const drafts = new Map<number, Draft>();   // per job: the text being edited or saved

/** What the helper keeps of a text: no trailing whitespace on a line or at either end. */
const kept = (s: string): string => s.replace(/\r\n?/g, "\n").split("\n").map((l) => l.trimEnd()).join("\n").trim();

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

function editor(draft: Draft, tabId: number, jobId: number, send: (m: PanelCommand) => void, show: () => void): HTMLElement {
  const box = el("div", "editor");
  const area = el("textarea");
  area.rows = 12;
  area.style.width = "100%";
  area.value = draft.text;
  area.dataset.jcq = `cover:${jobId}`;
  area.dataset.jcr = "text";
  const saveBtn = button("Save", "save", () => {
    if (!area.value.trim()) return;
    draft.text = area.value;
    Object.assign(draft, { sending: true, started: false });   // kept until a push shows it as the letter
    send({ kind: "cover_save", tabId, text: area.value });
    show();
  });
  area.addEventListener("input", () => {
    draft.text = area.value;
    saveBtn.disabled = !area.value.trim();
  });
  saveBtn.disabled = !area.value.trim();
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
  let draft = drafts.get(jobId);
  if (draft?.sending && c.text !== undefined && kept(c.text) === kept(draft.text)) draft = undefined;   // saved
  else if (draft?.sending && (c.busy || writing)) draft.started = true;                                   // on its way
  else if (draft?.sending && draft.started && c.state === "failed") draft.sending = false;                // not saved
  if (!draft) drafts.delete(jobId);
  const show = (): void => {
    const d = drafts.get(jobId);
    if (d && !d.sending) {
      body.replaceChildren(editor(d, tabId, jobId, send, show));
      return;
    }
    const out: HTMLElement[] = [];
    if (d) out.push(el("p", "status", "Saving your letter…"), el("div", "letter", d.text));
    if (writing && !d) out.push(el("p", "status", "Writing the cover letter…"));
    if (c.state === "failed") out.push(failure(c));
    if (d) {
      body.replaceChildren(...out);
      return;
    }
    if (c.text !== undefined) {
      out.push(el("div", "letter", c.text));
      if (c.words !== undefined) out.push(el("p", "note", `${c.words} ${c.words === 1 ? "word" : "words"}`));
      if (c.delivered) out.push(el("p", "note", c.delivered));
      if (c.deliverError) out.push(el("p", "error", c.deliverError));
      const actions = el("div", "actions");
      const edit = button("Edit", "link", () => { drafts.set(jobId, { text: c.text ?? "", sending: false }); show(); });
      const again = button("Regenerate", "link", () => send({ kind: "cover_regenerate", tabId }));
      edit.disabled = writing;
      again.disabled = writing || !!c.busy;
      actions.append(edit, again);
      out.push(actions);
    } else {
      const write = button("Write cover letter", "save", () => send({ kind: "cover_write", tabId }));
      write.disabled = writing || !!c.busy;
      if (!writing && c.field) out.push(el("p", "note", c.mode === "file" ? "The form takes a cover letter file." : "The form has a cover letter field."));
      out.push(write);
    }
    body.replaceChildren(...out);
  };
  show();
  return box;
}
