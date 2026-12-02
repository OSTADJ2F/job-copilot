export type FieldKind = "text"|"textarea"|"email"|"tel"|"number"|"date"|"select"|"radio"|"checkbox_group"|"checkbox"|"file"|"combobox"|"contenteditable";
export interface Field { id: string; frame: number; kind: FieldKind; label: string; section?: string; help?: string;
  required: boolean; value: string | string[] | boolean | null; maxlength?: number; options?: string[]; accept?: string; }
export type Source = "profile"|"answers"|"resume"|"inferred"|"drafted";
export interface PlanItem { id: string; action: "fill"|"ask_user"|"leave"; value?: string|string[]|boolean;
  source?: Source; reason?: string; question?: string; }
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
export interface ItemResult { id: string; state: "filled" | "same" | "user" | "failed" | "ask" | "left"; error?: string; }
/** Content (any frame) to background: an application form's fields, and for linking the page title, its first
 *  headings and its text without what form controls and labels say. `doc` names the frame's document: field
 *  IDs restart in every document, so a plan only ever goes back to the document it was made for. */
export interface FormMessage {
  kind: "form"; doc: string; frame: number; url: string; fields: Field[]; has_password: boolean;
  title: string; headings: string[]; text: string; jsonld: object[];
}
/** Content to background. `frame` asks for the sender's frame ID; `field_fix` for Claude's actions (FixAction[]). */
export type ContentMessage = PageMessage | FormMessage | { kind: "frame" } | { kind: "apply_clicked"; url: string }
  | ({ kind: "field_fix" } & FixRequest);
/** Background to one frame: fill these items, planned for document `doc` (the reply is ItemResult[]), or
 *  scroll a field into view. */
export type FrameCommand = { kind: "fill"; doc: string; items: PlanItem[] } | { kind: "scroll_to"; id: string };
/** A digested posting a form can be linked to. */
export interface PostingRef { key: string; title?: string; company?: string; }
/** The job a tab is applying for. */
export interface AppJob { job_id: number; key: string; title?: string; company?: string; }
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
  autoFill: boolean;
}

/** Background to panel, over the port named "panel": the active tab of the panel's window. */
export interface PanelPush { state: TabState | null; connected: boolean; tabId?: number; app?: AppView | null; }
/** Panel to background. */
export type PanelCommand = { kind: "hello"; windowId: number } | { kind: "save"; key: string }
  | { kind: "scroll_to"; tabId: number; frame: number; id: string } | { kind: "fill"; tabId: number }
  | ({ kind: "answer"; tabId?: number } & AnswerRequest);
