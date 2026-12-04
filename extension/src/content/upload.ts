import type { AttachCommand, AttachReply, FilePart, FileReply, FileRequest, FillResult, FrameCommand, ParserChange } from "../shared/types";
import { DOC, fillField } from "./fill";
import { ownerOf, userEdited, valuesSet } from "./ownership";
import { outline } from "./mark";
import { CAP_MS, settled, watchSettle, type SettleOptions } from "./settle";
import { describedField, snapshotFields } from "./snapshot";
import { checkValue } from "./verify";
import { fieldElement } from "./widgets";

/*
 * The résumé upload, in one frame. attachFile puts a file in a form's file input the way a user's pick does: the
 * input's file list from a DataTransfer, then input and change events (bubbling), and the name read back. The input
 * is never clicked, so no file dialog opens. Many sites (Greenhouse, Lever, Ashby, Workday) read an uploaded résumé
 * and fill fields from it: once the page settles, restoreFilled puts back each value this frame's plans set that the
 * page now shows differently, unless the user edited that field; then again after each later burst of changes, up
 * to CAP_MS after the attach and once at the cap (a parser that waits on the network). Fields this frame never set
 * keep whatever the site put there. A file of the user's own (one there that this frame did not attach, or one they
 * picked: a trusted change) is never replaced unless they ask. The file comes from the helper through the
 * background, in base64 parts all cut from one version of it (fetchFile).
 */

const COVER = /cover\s*letter/i;
const RESUME = /r[eé]sum[eé]|\bcv\b|curriculum/i;
/** A cover letter field: its label names one, and not a résumé too ("Resume/CV or Cover Letter" takes the résumé). */
const isCover = (label: string): boolean => COVER.test(label) && !RESUME.test(label);
const WORD = new Set([".doc", ".docx", "application/msword",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document"]);
const MAX_PARTS = 50;   // 35 MB of base64: far more than any résumé
const BURST_MS = 250;   // a later burst of changes is over after this long without one
export const REMOVED = "the site removed the file";
const OWN = "you chose your own file";

export type Restored = AttachReply["restored"][number];
/** Where restores after the first settle run and go: the session's turn, and the background (`changed`: what the
 *  parser changed and was not put back, with `restore: "ask"`). */
export interface Later { run<T>(work: () => Promise<T>): Promise<T>; report(restored: Restored[], changed?: ParserChange[]): void }
export type AttachOptions = SettleOptions & { later?: Later };
const NOW: Later = { run: (work) => work(), report: () => {} };

/** The format to upload into a field with this `accept`: a Word file when it takes .doc or .docx and not .pdf,
 *  else a PDF. */
export function formatFor(accept: string | null | undefined): "pdf" | "docx" {
  const types = (accept ?? "").split(",").map((t) => t.trim().toLowerCase()).filter(Boolean);
  const pdf = types.some((t) => t === ".pdf" || t === "application/pdf");
  return types.some((t) => WORD.has(t)) && !pdf ? "docx" : "pdf";
}

/** Every part of the file, one after another, joined; null when a part came from another version of the file. */
async function fetchOnce(get: (part: number) => Promise<FileReply | null | undefined>):
  Promise<{ name: string; mime: string; b64: string } | null> {
  const chunks: string[] = [];
  let first: FilePart | undefined;
  for (let part = 0; part < (first?.parts ?? 1); part++) {
    const r = await get(part);
    if (!r?.ok) throw new Error(r?.error ?? "no reply from the helper");
    if (!first && !(r.parts >= 1 && r.parts <= MAX_PARTS)) throw new Error(`a file in ${r.parts} parts`);
    first ??= r;
    if (r.part !== part) throw new Error(`asked for part ${part}, got ${r.part}`);
    if (r.version !== first.version || r.name !== first.name || r.parts !== first.parts) return null;
    chunks.push(r.b64);
  }
  return { name: first!.name, mime: first!.mime, b64: chunks.join("") };
}

/** Asks for every part of a file and joins them. When the file changes on the way (a revert renders a new one), it
 *  starts again from part 0 once; throws when it changes again, or a part is refused. */
export async function fetchFile(get: (part: number) => Promise<FileReply | null | undefined>):
  Promise<{ name: string; mime: string; b64: string }> {
  return (await fetchOnce(get)) ?? (await fetchOnce(get)) ?? Promise.reject(new Error("the file changed while it was sent; try again"));
}

const ours = new WeakMap<HTMLInputElement, { name: string; size: number }>();   // the file this frame attached last
const picked = new WeakSet<HTMLInputElement>();                                   // a trusted change with files
let tracking = false;

/** Starts noting the user's own file picks in this frame (once): a trusted change while the input holds files,
 *  seen before the site's own handlers (capture), which may clear the input. */
export function trackFilePicks(): void {
  if (tracking) return;
  tracking = true;
  document.addEventListener("change", (e) => {
    const el = e.composedPath()[0];
    if (e.isTrusted && el instanceof HTMLInputElement && el.type === "file" && el.files?.length) picked.add(el);
  }, true);
}

/** The input holds a file of the user's own: one this frame did not attach (by name and size), or one they picked,
 *  even if the site has cleared the input since. A click that opened the dialog and picked nothing is not one. */
export function usersOwnFile(el: HTMLInputElement): boolean {
  if (picked.has(el)) return true;
  const f = el.files?.[0], mine = ours.get(el);
  return !!f && !(mine && mine.name === f.name && mine.size === f.size);
}

/** Puts one file (`b64`: its bytes) in file input `fieldId` and reads its name back. Error REMOVED: the events went
 *  out and the site took the file out again. */
export async function attachFile(fieldId: string, name: string, mime: string, b64: string): Promise<FillResult> {
  const id = fieldId;
  const el = fieldElement(id);
  if (!el) return { id, ok: false, error: "not found" };
  if (!(el instanceof HTMLInputElement) || el.type !== "file") return { id, ok: false, error: "not a file field" };
  try {
    const raw = atob(b64);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    const file = new File([bytes], name, { type: mime });
    const list = new DataTransfer();
    list.items.add(file);
    el.files = list.files;
    ours.set(el, { name, size: file.size });
    picked.delete(el);
    for (const type of ["input", "change"]) el.dispatchEvent(new Event(type, { bubbles: true, composed: true }));
  } catch (e) {
    return { id, ok: false, error: String(e) };
  }
  const got = el.files?.[0]?.name ?? "";
  return got === name ? { id, ok: true, got } : { id, ok: false, got, error: REMOVED };
}

/** The fields holding the extension's own value right now: the only ones a restore may put back. */
export function ownedNow(): Set<string> {
  const out = new Set<string>();
  for (const id of valuesSet().keys()) {
    const field = describedField(id);
    if (field && ownerOf(field) === "extension") out.add(id);
  }
  return out;
}

/** Each value this frame's plans set in this document that the page now shows differently (read the way a fill
 *  reads it back), set again: outlined amber once back, red when it would not go back. A field the user edited, or
 *  one this frame never set, or (`ours` given) one that was not the extension's when the attach started, is left
 *  alone. `done` (per attach) keeps what was put back: a field set back to the
 *  same value again is not outlined or reported again. */
export async function restoreFilled(done = new Map<string, { key: string; ok: boolean }>(), ours?: ReadonlySet<string>): Promise<Restored[]> {
  const out: Restored[] = [];
  for (const [id, set] of valuesSet()) {
    const field = describedField(id), el = fieldElement(id);
    if (set.doc !== DOC || !field || !el || userEdited(id) || checkValue(field, el, set.value).ok) continue;
    if (ours && !ours.has(id)) continue;   // not the extension's when the attach started: the user's or the site's
    const r = await fillField(field, set.value);
    const key = JSON.stringify(set.value), was = done.get(id);
    done.set(id, { key, ok: r.ok });
    if (was?.key === key && was.ok === r.ok) continue;
    outline(field, r.ok ? "amber" : "red");
    out.push(r.ok ? { id, ok: true } : { id, ok: false, error: r.error ?? "value did not stick" });
  }
  return out;
}

/** The fields `restoreFilled` would put back, left as the page shows them: each with the extension's value and the
 *  page's. `seen` (per attach): a field already reported with the same page value is not reported again. */
export function changedFields(ours: ReadonlySet<string>, seen = new Map<string, string>()): ParserChange[] {
  const out: ParserChange[] = [];
  for (const [id, set] of valuesSet()) {
    const field = describedField(id), el = fieldElement(id);
    if (set.doc !== DOC || !field || !el || userEdited(id) || !ours.has(id)) continue;
    const check = checkValue(field, el, set.value);
    if (check.ok) continue;
    const key = JSON.stringify(check.got ?? null);
    if (seen.get(id) === key) continue;
    seen.set(id, key);
    out.push({ id, was: set.value, now: check.got });
  }
  return out;
}

/** The background's restore command (Restore mine): the extension's values back in these fields, where they are
 *  still the extension's (never one the user edited meanwhile). Null: the frame shows another document now. */
export function restoreCommand(cmd: Extract<FrameCommand, { kind: "restore" }>): Promise<Restored[]> | null {
  if (cmd.doc !== DOC) return null;
  return restoreFilled(new Map(), new Set(cmd.ids));
}

/** After the first restore: restores again after each later burst of changes (attributes and text too, but not
 *  the restore's own) until `until`, and once at `until`; what comes back goes to `later.report`. With `ask`, nothing
 *  is put back: what the parser changed since is reported instead. */
function watchLater(until: number, done: Map<string, { key: string; ok: boolean }>, later: Later, ours: ReadonlySet<string>,
  ask?: Map<string, string>): void {
  let chain: Promise<unknown> = Promise.resolve();
  let running = false;
  const again = (): void => {
    if (ask) {
      chain = chain.then(() => later.run(async () => changedFields(ours, ask)))
        .then((c) => { if (c.length) later.report([], c); }, () => {});
      return;
    }
    chain = chain.then(() => later.run(async () => {
      running = true;
      try { return await restoreFilled(done, ours); } finally { running = false; }
    })).then((r) => { if (r.length) later.report(r); }, () => {});
  };
  const stop = watchSettle(document, again, () => running, { quietMs: BURST_MS, capMs: 4 * BURST_MS, all: true });
  setTimeout(() => { stop(); again(); }, Math.max(0, until - Date.now()));
}

type Outcome = Omit<AttachReply, "fields">;

async function attachAndSettle(id: string, file: { name: string; mime: string; b64: string }, opts: AttachOptions,
  restore: boolean | "ask"): Promise<Outcome> {
  const until = Date.now() + (opts.capMs ?? CAP_MS);
  const ours = ownedNow();   // decided before the parser runs: what it overwrites is put back only where it was ours
  const r = await attachFile(id, file.name, file.mime, file.b64);
  const field = describedField(id);
  if (field) outline(field, r.ok ? "green" : "red");
  if (!r.ok && r.error !== REMOVED) return { ok: false, error: r.error, restored: [] };
  await settled(document, { quietMs: opts.quietMs, capMs: opts.capMs });   // a site that took the file out read it too
  const done = new Map<string, { key: string; ok: boolean }>();
  if (restore === "ask") {   // the user decides (the panel's Restore mine / Keep the site's): nothing is put back
    const seen = new Map<string, string>();
    const changed = changedFields(ours, seen);
    watchLater(until, done, opts.later ?? NOW, ours, seen);
    return r.ok ? { ok: true, name: file.name, restored: [], changed } : { ok: false, removed: true, error: REMOVED, restored: [], changed };
  }
  const restored = restore ? await restoreFilled(done, ours) : [];
  if (restore) watchLater(until, done, opts.later ?? NOW, ours);
  return r.ok ? { ok: true, name: file.name, restored } : { ok: false, removed: true, error: REMOVED, restored };
}

/** Attaches the résumé, waits for the page to settle (a résumé parser runs), then puts back what it overwrote,
 *  and keeps doing so for later writes until the cap (`opts.later`). */
export function attachResumeAndRestore(fieldId: string, name: string, mime: string, b64: string,
  opts: AttachOptions = {}): Promise<Outcome> {
  return attachAndSettle(fieldId, { name, mime, b64 }, opts, true);
}

/** The background's attach command: refused for another document, a cover letter field (the résumé) or any other
 *  field (`which: "cover"`: the cover letter PDF, outlined amber), or (unless `force`) a field holding the user's
 *  own file, checked again just before attaching (they may pick one meanwhile); else the file's parts are fetched
 *  through `get`, in the format the field accepts, attached, and with `restore` the parser's overwrites are put
 *  back. `frame`: for the snapshot. */
export async function attachCommand(cmd: AttachCommand, get: (req: FileRequest) => Promise<FileReply | null | undefined>,
  frame: number, opts: AttachOptions = {}): Promise<AttachReply> {
  const no = (error: string): AttachReply => ({ ok: false, error, restored: [] });
  if (cmd.doc !== DOC) return no("the page changed");
  const field = describedField(cmd.id), el = fieldElement(cmd.id);
  if (!field || !el) return no("not found");
  const cover = cmd.which === "cover";
  if (cover !== isCover(field.label)) return no(cover ? "not a cover letter field" : "a cover letter field");
  const theirs = (): boolean => {
    const now = fieldElement(cmd.id);
    return !cmd.force && now instanceof HTMLInputElement && usersOwnFile(now);
  };
  if (theirs()) return no(OWN);
  const format = formatFor(el.getAttribute("accept"));
  if (cover && format !== "pdf") return no("this field takes Word files only; the cover letter is a PDF");
  let file;
  try {
    file = await fetchFile((part) => get({ kind: "file", job_id: cmd.job_id, which: cover ? "cover" : "resume", part, format,
      original: !cover && cmd.original }));
  } catch (e) {
    return no(e instanceof Error ? e.message : String(e));
  }
  if (theirs()) return no(OWN);   // picked while the file was on its way; nothing awaits from here to the attach
  const done = await attachAndSettle(cmd.id, file, opts, cover ? false : cmd.restore);
  if (cover && done.ok && field) outline(field, "amber");   // a drafted document: the user reads it before submitting
  return (done.ok || done.removed) && cmd.snapshot ? { ...done, fields: await snapshotFields(document, frame) } : done;
}

/** The background's outline command (the résumé field waits for its file): false for another document. */
export function outlineCommand(cmd: Extract<FrameCommand, { kind: "outline" }>): boolean {
  const field = cmd.doc === DOC ? describedField(cmd.id) : undefined;
  if (!field || !fieldElement(cmd.id)) return false;
  outline(field, cmd.color);
  return true;
}
