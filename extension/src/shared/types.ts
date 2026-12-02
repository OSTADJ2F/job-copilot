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
/** Background to panel, over the port named "panel". */
export interface PanelPush { state: TabState | null; connected: boolean; }
/** Panel to background. */
export type PanelCommand = { kind: "hello"; windowId: number } | { kind: "save"; key: string };
