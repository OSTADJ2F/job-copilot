import type { Behaviour, Category, PresetName, Settings, SettingsPatch } from "./settings";
export type FieldKind = "text"|"textarea"|"email"|"tel"|"number"|"date"|"select"|"radio"|"checkbox_group"|"checkbox"|"file"|"combobox"|"contenteditable";
export interface Field { id: string; frame: number; kind: FieldKind; label: string; section?: string; help?: string;
  required: boolean; value: string | string[] | boolean | null; maxlength?: number; options?: string[]; accept?: string; }
export type Source = "profile"|"answers"|"resume"|"inferred"|"drafted";
export interface PlanItem { id: string; action: "fill"|"ask_user"|"leave"; value?: string|string[]|boolean;
  source?: Source; reason?: string; question?: string; /** The user edited the value in the panel. */ edited?: boolean;
  /** A bulk fill may replace a value the site prefilled into this field. */ replaceSite?: boolean;
  /** What kind of question Claude took it for (fill_plan): its category rule applies. */ category?: Category; }
export interface FillResult { id: string; ok: boolean; got?: unknown; error?: string; }
export interface FixAction { do: "click"|"type"|"key"|"wait_for"|"choose"; selector: string; text?: string; key?: string; timeout_ms?: number; }
export interface FixRequest { field: Field; html: string; target: string | string[] | boolean; attempts: string[]; }
export interface HelperRequest { id: number; type: string; [k: string]: unknown; }
export interface HelperResponse { id: number; ok: boolean; result?: unknown; error?: string; code?: string; reset_at?: string; }

export interface Digest {
  title?: string; company?: string; one_liner?: string; location?: string; work_mode?: string; salary?: string;
  seniority?: string; years_required?: string | number; stack?: string[]; must_have?: string[];
  nice_to_have?: string[]; restrictions?: string[]; flags?: string[]; apply_type?: string;
}
export interface DigestResult { key: string; cached: boolean; found: boolean; digest: Digest | null; }
export interface PageMessage { kind: "page"; url: string; text: string; jsonld: object[]; hint: string | null; }
export interface TabError { code: string; message: string; reset_at?: string; }
export interface TabState {
  url: string;
  status: "reading" | "ready" | "error";
  result?: DigestResult;
  error?: TabError;
  saved?: boolean;
  saving?: boolean;
  /** Identifies the digest request in flight (url, text length, text hash). */
  reqKey?: string;
}

// ---- application session

/** What a frame did with one plan item: filled it (or it already showed the value: "same"), left it to the
 *  user who edited it ("user"), could not fill it, outlined it as a question, or left it alone. */
export interface ItemResult { id: string; state: "filled" | "same" | "user" | "site" | "failed" | "ask" | "left" | "stopped"; error?: string;
  /** What the field held before the write (for undo). */
  before?: Field["value"]; }
/** Content (any frame) to background: an application form's fields, and for linking the page title, its first
 *  headings and its text without what form controls and labels say. `doc` names the frame's document: field
 *  IDs restart in every document, so a plan only ever goes back to the document it was made for. */
export interface FormMessage {
  kind: "form"; doc: string; frame: number; url: string; fields: Field[]; has_password: boolean;
  title: string; headings: string[]; text: string; jsonld: object[];
  /** The frame shows Workday's "Autofill with Resume" step (sites.ts WORKDAY_AUTOFILL). */
  autofill?: boolean;
}
/** What a frame held in one field when the user clicked submit. `source`: the plan source the extension filled it from. */
export interface CapturedField { label: string; kind: FieldKind; source?: Source; user_edited: boolean; options?: string[]; }
/** Content (any frame) to background: the user submitted; the frame's field values (never files' contents or consent).
 *  `held`: no tagged field is left on the page (a review step), but this document held some: the steps before count. */
export interface SubmitMessage {
  kind: "submit"; doc: string; url: string; values: Record<string, unknown>; fields: Record<string, CapturedField>; held?: boolean;
  /** Every field of the document as a passive scan read it at the click (none is probed): an application filled by
   *  hand, never scanned, is recorded too. */
  scanned?: Field[];
}
/** Content (any frame) to background: the user clicked Next or Continue on a multi-step form; what this step held
 *  (read only, as a submit's capture is). Never a submit. */
export interface StepMessage { kind: "step"; doc: string; url: string; values: Record<string, unknown>; fields: Record<string, CapturedField>; }
/** Content to background: the page changed a lot after a submit (most of its text, or a dialog): its visible text. */
export interface PageChangedMessage { kind: "page_changed"; text: string; }
/** Content to background: one part of a file to upload, for the tab's job (the reply is FileReply). */
export interface FileRequest {
  kind: "file"; job_id: number; which: "resume" | "cover"; part: number; format: "pdf" | "docx"; original: boolean;
}
/** One part of a file from the helper: `b64` is a slice of the whole file's base64, `parts` slices in all, cut
 *  from the file version `version` ("<mtime_ns>-<size>"): parts of two versions never belong together. */
export interface FilePart { name: string; mime: string; part: number; parts: number; version: string; b64: string; }
export type FileReply = ({ ok: true } & FilePart) | { ok: false; error: string };
/** Content to background: fields of document `doc` put back after the site's résumé parser wrote them again, after
 *  the attach command had replied (a slow parser). */
export interface RestoredMessage { kind: "restored"; doc: string; restored: AttachReply["restored"]; changed?: ParserChange[] }
/** A field the site's résumé parser changed from the value the extension had set (`restore: "ask"`): not put back. */
export interface ParserChange { id: string; was: unknown; now: unknown }
/** Content to background. `frame` asks for the sender's frame ID; `field_fix` for Claude's actions (FixAction[]). */
/** Content to background: the launcher's own UI settings (its place, or hidden), never anything else. */
export interface UiPatchMessage { kind: "ui_patch"; patch: { launcherPos?: { x: number; y: number }; launcher?: false } }
export type ContentMessage = UiPatchMessage | PageMessage | SignalMessage | ActivityMessage | IntentMessage | { kind: "frame" } | { kind: "apply_clicked"; url: string }
  | ({ kind: "field_fix" } & FixRequest) | FileRequest | RestoredMessage | SubmitMessage | StepMessage | PageChangedMessage;
/** Background to a frame: attach the job's résumé (the tailored one, or the master with `original`) to file field
 *  `id` of document `doc`. `restore`: then put back the fields the site's parser overwrote; `snapshot`: reply with
 *  the frame's fields as they are afterwards; `force`: even over a file the user chose (the panel asked). */
export interface AttachCommand {
  kind: "attach"; doc: string; id: string; job_id: number; original: boolean; snapshot: boolean; force: boolean;
  /** true: put back what the site's parser overwrote; "ask": report it (`changed`) and leave it; false: neither. */
  restore: boolean | "ask";
  /** "cover": the job's cover letter PDF, into a cover letter field. Absent: the résumé. */
  which?: "cover";
}
/** What attaching did: the file name the field shows, the fields set again after the parser (ok: they show our
 *  value again), and with `snapshot`, the frame's fields. `removed`: the file went in and the site took it out of
 *  the field again (the page was still settled and restored). */
export interface AttachReply {
  ok: boolean; name?: string; error?: string; removed?: boolean; restored: { id: string; ok: boolean; error?: string }[];
  fields?: Field[]; changed?: ParserChange[];
}
/** Background to one frame: fill these items, planned for document `doc` (the reply is ItemResult[]), scroll a
 *  field into view, attach the résumé (AttachReply), or outline a field of document `doc`. */
export type FrameCommand = { kind: "fill"; doc: string; items: PlanItem[]; run?: number; explicit?: boolean }
  /** Put back the extension's values in these fields the site's parser changed (AttachReply["restored"]; null: another document). */
  | { kind: "restore"; doc: string; ids: string[] }
  | { kind: "abort"; run: number } | { kind: "scroll_to"; id: string }
  | { kind: "scan"; scope: ScanScope; probe: boolean } | { kind: "describe" }
  | AttachCommand | { kind: "outline"; doc: string; id: string; color: "red" }
  | { kind: "page_text" } | { kind: "read_page" }
  | { kind: "undo"; doc: string; items: { id: string; before: Field["value"] }[] }
  | MarksCommand | { kind: "launcher"; state: LauncherState | null }
  /** The field the focus is in, or the one last right-clicked: its ID (tagged now if needed), null if none. */
  | { kind: "focused_field" } | { kind: "context_field" }
  /** The worker (re)started and knows nothing of the page: say again what the form looks like; the badges and the
   *  launcher it drew before go until it says what they are now. */
  | { kind: "resignal" };
/** What the page's launcher shows (spec §6.2), for the top frame. */
export interface LauncherState {
  /** The site is on, and this tab is not paused. */
  enabled: boolean; paused: boolean;
  /** A posting was read here; a frame shows a form (its visible fields; those no scan has read yet). */
  posting: boolean; form: boolean; fields: number; fresh: number; scanned: boolean;
  /** Ticked fields with a value to write; fields that need the user; fields filled; the last run that can be undone. */
  ready: number; needs: number; filled: number; lastRun?: number;
  run?: RunView;
  /** Choose-fields mode is on (spec §6.3), and how many fields are ticked. */
  choosing?: boolean; selected?: number;
}
/** What a field's badge shows (spec §6.1), one per ledger entry of the frame's document. */
export type BadgeKind = "idle" | "working" | "ready" | "filled" | "inferred" | "ask" | "failed" | "skipped" | "yours" | "left";
export interface BadgeState {
  id: string; sig: string; state: BadgeKind; label: string; kind: FieldKind;
  value?: Value; source?: Source; reason?: string; question?: string; error?: string; leftWhy?: string;
  /** Ticked for Fill selected (the ledger's `selected`, and not skipped). */
  selected?: boolean;
}
/** Background to a frame: the badges of its document's fields (sent on every change of the tab's ledger), and the
 *  documents a file field's badge can attach. */
export interface MarksCommand { kind: "marks"; doc: string; entries: BadgeState[]; docs: DocKind[]; choosing?: boolean }
// ---- the Documents dock (spec §7.7)

/** The dock's three files: the master résumé as a PDF, a job's tailored résumé, its cover letter. */
export type DocKind = "base" | "tailored" | "cover";
/** One of them, as the helper's `documents` says (path and name are its upload copy in data/upload). "unknown": not
 *  heard from the helper yet. The tab decorates it: `inForm`, the form's field holds it (attached here); `attach`,
 *  the form has a file field for it. */
export interface DocView {
  state: "ready" | "none" | "running" | "failed" | "unknown";
  name?: string; path?: string; version?: string; bytes?: number; note?: string; error?: string;
  inForm?: boolean; attach?: boolean;
}
/** The documents the dock shows: the job's (`jobId`, its `title` and `company` when known), and whether it is the
 *  tab's own job (`own`: Tailor now and Write one act on it) or one the user pinned. */
export interface DocsView {
  jobId?: number; title?: string; company?: string; own?: boolean; pinned?: boolean; folder?: string;
  base: DocView; tailored: DocView; cover: DocView;
}

/** A digested posting a form can be linked to. */
export interface PostingRef { key: string; title?: string; company?: string; }
/** The job a tab is applying for. */
export interface AppJob { job_id: number; key: string; title?: string; company?: string; /** The job's status (the helper's), as last heard. */ status?: string; }
/** A question the plan could not answer: the field's id and kind, and its options when it has them. */
export interface AppQuestion { id: string; frame: number; kind: FieldKind; question: string; options?: string[]; }
/** The user's answer to a question: the exact option text, or a list of them for a checkbox group. */
export interface AnswerRequest { field_id: string; field_kind: FieldKind; question: string; answer: string | string[]; options: string[]; }
/** What answering did: saved to the answers bank, and filled into the form right away (or why not). */
export interface AnswerOutcome { saved: boolean; filled: boolean; error?: string; }
/** The panel's application view of one tab. idle: linked, nothing running; ready: auto-fill is off. */
export interface AppView {
  status: "linking" | "reading" | "filling" | "done" | "unlinked" | "ready" | "idle" | "error";
  job?: AppJob;
  /** The number of fields being filled ("Filling N fields…"). */
  total?: number;
  counts?: { filled: number; amber: number; red: number };
  amber: { id: string; frame: number; label: string; reason: string }[];
  red: { id: string; frame: number; label: string; why: string }[];
  questions: AppQuestion[];
  /** A line of feedback on the last answer ("Saved — the form changed, so it wasn't filled"). */
  notice?: string;
  /** Field IDs whose answers are being saved: their controls stay disabled. */
  answering?: string[];
  error?: TabError;
  /** The tab is linked but its page shows no form (a review step, the page after a submit): the view keeps the job's
   *  header, résumé, cover letter and record (Mark applied), and nothing to fill. */
  formless?: boolean;
  /** The job's tailored résumé, once known (background/resume.ts). */
  resume?: ResumeView;
  /** The job's cover letter (background/cover.ts), whenever the tab is linked to a job. */
  cover?: CoverView;
  /** The tab's submit and the job's application record (background/record.ts). */
  record?: RecordView;
}

/** `applied`: the job is applied (a confirmation page, or Mark applied). `checking`: a page after a submit is being
 *  read; `marking`: Mark applied is in flight; `note`: why the job was left as it is; `error`: why neither worked. */
export interface RecordView { applied: boolean; checking?: boolean; marking?: boolean; note?: string; error?: string; }

/** The cover letter of a tab's job. `mode`: how Write cover letter delivers it ("file" when the form's cover letter
 *  field takes a file, else "text"); `field`: the form has a cover letter field. `delivered`: what the field got;
 *  `deliverError`: why it got nothing. */
export interface CoverView {
  state: "none" | "writing" | "ready" | "failed";
  mode: "text" | "file";
  field: boolean;
  /** A request is in flight, delivery to the form included: Regenerate waits; a Save is queued by the background. */
  busy?: boolean;
  text?: string;
  words?: number;
  error?: string;
  code?: string;
  reset_at?: string;
  delivered?: string;
  deliverError?: string;
}

/** One edit of the tailored résumé (tailor.json). */
export interface ResumeEdit { block_id: string; old: string; new: string; reason: string; reverted: boolean; }
/** The tailored résumé of a tab's job, and what happened to the tab's résumé field. */
export interface ResumeView {
  state: "none" | "running" | "ready" | "failed" | "interrupted";
  changes: number;
  error?: string;
  code?: string;
  reset_at?: string;
  /** The edits, once the panel asked to compare. */
  edits?: ResumeEdit[];
  /** The block of the revert in flight; the last revert's refusal. */
  reverting?: string;
  revertError?: { block_id: string; message: string };
  /** The tab's résumé field: being attached, the file name it was given (`original`: the master résumé), or why not;
   *  `removed`: the site took the file out of the field again. */
  attaching?: boolean;
  attached?: string;
  original?: boolean;
  attachError?: string;
  removed?: boolean;
  /** The résumé field still holds the file attached for another job (before a relink or Change). */
  otherJob?: boolean;
  /** Workday's "Autofill with Resume" step is showing. */
  autofillStep?: boolean;
  /** Fields the site's résumé parser changed from the extension's values, waiting for Restore mine / Keep the site's. */
  parserChanged?: { id: string; label: string }[];
}

/** A line of the activity log: what the extension did, and what set it off ("you clicked Fill all", "Auto mode"). */
export interface ActivityLine { text: string; why: string; at: number }
/** Background to panel, over the port named "panel": the active tab of the panel's window. */
export interface PanelPush {
  state: TabState | null; connected: boolean; tabId?: number; app?: AppView | null;
  /** The active tab's host (none for a page without one), what the extension may do there, and whether the user
   *  paused the tab. */
  host?: string; behaviour?: Behaviour; paused?: boolean;
  /** The tab's form: what the frames signal and what the ledger holds. */
  form?: FormView | null;
  /** What the extension did on the tab, newest first. */
  activity?: ActivityLine[];
  /** The Documents dock: the base résumé, and the tailored résumé and cover letter of the job it shows. */
  docs?: DocsView;
  /** Automatic reading is paused until this time (ms since the epoch): Claude's usage limit was reached. */
  pausedUntil?: number;
  /** Every setting (settings.ts), and the helper's version once it answered a ping. */
  settings?: Settings;
  helperVersion?: string;
  /** The Claude model every task uses, once the helper has said (the helper's `model`). */
  model?: ClaudeModel;
}

/** The models the user can choose between. */
export type ClaudeModel = "haiku" | "sonnet";
export const isClaudeModel = (v: unknown): v is ClaudeModel => v === "haiku" || v === "sonnet";

/** A job of the My jobs view (the helper's `jobs_list`). `key` is the job's dedupe key. */
export interface JobRow { id: number; key: string; company: string; title: string; status: string; applied_at: string | null; url: string | null; }
/** Background to panel: the answer to a panel command that carried a `rid`. */
/** A saved answer's value: text, a list of texts (a multi-choice), or yes/no (a consent). */
export type AnswerValue = string | string[] | boolean;
/** One entry of the answers bank as the helper lists it (secrets never). */
export interface AnswerRow { q: string; answer: AnswerValue; kind: "factual" | "freetext" | "eeo" | "consent"; scope: string;
  source: "user" | "profile" | "model-approved" | "inferred"; options_seen: string[]; }
export interface PanelReply { kind: "reply"; rid: number; ok: boolean; result?: unknown; error?: string; }
/** Panel to background. */
export type PanelCommand = { kind: "hello"; windowId: number } | { kind: "save"; key: string }
  | { kind: "scroll_to"; tabId: number; frame: number; id: string }
  | ({ kind: "cmd"; tabId: number } & UserCommand)
  | { kind: "settings_patch"; patch: SettingsPatch }
  | ({ kind: "answer"; tabId?: number } & AnswerRequest)
  | { kind: "resume_compare" | "resume_retry" | "resume_original"; tabId: number }
  | { kind: "resume_revert"; tabId: number; block_id: string }
  | { kind: "mark_applied"; tabId: number; job_id: number }
  | { kind: "cover_write" | "cover_regenerate"; tabId: number } | { kind: "cover_save"; tabId: number; text: string }
  | { kind: "jobs_load"; rid: number }
  /** The Answers view: the answers bank (helper answers_list / answer_update / answer_delete). */
  | { kind: "answers_load"; rid: number }
  | { kind: "answer_update"; rid: number; q: string; scope: string; answer: AnswerValue }
  | { kind: "answer_delete"; rid: number; q: string; scope: string }
  /** The dock: shows a job's documents (`pin`; null: the tab's job again) and asks the helper for them again. */
  | { kind: "docs_load"; pin?: number | null }
  | { kind: "doc_file"; rid: number; which: DocKind; job_id?: number; format: "pdf" | "docx"; part: number }
  | { kind: "doc_reveal"; which: DocKind; job_id?: number }
  | { kind: "doc_attach"; tabId: number; which: DocKind }
  | { kind: "job_update"; rid: number; job_id: number; status?: string; note?: string }
  | { kind: "job_mark_applied"; rid: number; job_id: number; key: string }
  | { kind: "model_set"; model: ClaudeModel }
  | { kind: "change_job"; tabId: number; key: string }
  | { kind: "read_posting"; tabId: number }
  /** After a site's résumé parser changed fields the extension had filled: put its values back, or keep the site's. */
  | { kind: "restore_mine" | "keep_sites"; tabId: number };

// ---- the field ledger (spec §5.2)

export type Owner = "none" | "extension" | "user" | "site";
export type EntryStatus = "scanned" | "suggesting" | "suggested" | "question" | "filling" | "filled" | "failed" | "left";
export type Value = string | string[] | boolean;
export interface Suggestion { value?: Value; source?: Source; reason?: string; question?: string; edited?: boolean }
export interface FieldEntry {
  id: string; frame: number; doc: string; field: Field; sig: string; category: Category; status: EntryStatus;
  suggestion?: Suggestion; selected: boolean; skipped: boolean; owner: Owner; autoFilled: boolean;
  written?: { value: Value; before: Field["value"]; at: number; run: number }; error?: string; leftWhy?: string;
}
/** What FormMessage carried, kept per frame by the ledger (record.ts, resume.ts, cover.ts read it). */
export type FrameForm = Omit<FormMessage, "kind">;
export interface RunView { id: number; kind: "scan" | "suggest" | "fill"; done: number; total: number; paused?: boolean }
export interface EntryView {
  id: string; frame: number; sig: string; label: string; kind: FieldKind; section?: string; required: boolean;
  options?: string[]; category: Category; status: EntryStatus; selected: boolean; skipped: boolean; owner: Owner;
  value?: Value; source?: Source; reason?: string; question?: string; edited?: boolean; error?: string; leftWhy?: string;
}
export interface FormView {
  found: boolean; fields: number; fresh: number; scanned: boolean; entries: EntryView[]; run?: RunView; lastRun?: number; match?: PostingRef;
}

// ---- signals and scans (spec §5.6)

/** Content (any frame) to background: what the frame's form looks like now, cheaply (no field is read or tagged).
 *  `fresh`: visible fields no scan of this document tagged yet; `kept`: tagged fields still on the page. */
export interface SignalMessage { kind: "signal"; doc: string; url: string; form: boolean; fields: number; fresh: number; kept: number }
export type ScanScope = "all" | "fresh" | { id: string } | { focused: true };
export interface ScanReply { doc: string; frame: number; url: string; fields: Field[]; has_password: boolean; autofill?: boolean }
/** The page as linking needs it: no field is read. */
export interface DescribeReply { doc: string; url: string; title: string; headings: string[]; text: string; jsonld: object[]; has_password: boolean; autofill?: boolean }
/** Content to background: the user typed or clicked in the form (pause-when-typing, ownership). */
/** The user's key or click in the form. `focus`: only a click into a text field, which pauses a fill but leaves the
 *  field the extension's (typing takes it). */
export interface ActivityMessage { kind: "activity"; doc: string; id?: string; focus?: boolean }

// ---- commands from the page and the panel (spec §8.1)

export type IntentAction = "scan" | "scan_fresh" | "suggest" | "fill" | "fill_selected" | "fill_all" | "skip" | "include"
  | "select" | "unselect" | "undo" | "undo_last" | "stop" | "resume" | "never" | "ask_always"
  | "pause_tab" | "unpause_tab" | "set_mode" | "open_panel" | "choose_on" | "choose_off";
/** Content (a field's badge, the launcher; any frame) to background: what the user asked for on the page. */
export interface IntentMessage { kind: "intent"; doc: string; action: IntentAction; id?: string; mode?: PresetName; which?: UserCommand["which"]; site?: boolean }
/** A user command, from the panel (PanelCommand {kind: "cmd", tabId} & UserCommand) or from a page intent. */
export interface UserCommand {
  action: IntentAction | "edit" | "attach"; ids?: string[]; value?: Value; replaceSite?: boolean;
  mode?: PresetName; which?: "base" | "tailored" | "cover";
  /** The frame the command came from (a field's badge): a field the ledger does not know yet is scanned there first. */
  frame?: number;
  /** A never-fill rule from a badge: for this site only. */
  site?: boolean;
}
