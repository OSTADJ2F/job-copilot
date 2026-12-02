export type FieldKind = "text"|"textarea"|"email"|"tel"|"number"|"date"|"select"|"radio"|"checkbox_group"|"checkbox"|"file"|"combobox"|"contenteditable";
export interface Field { id: string; frame: number; kind: FieldKind; label: string; section?: string; help?: string;
  required: boolean; value: string | string[] | boolean | null; maxlength?: number; options?: string[]; accept?: string; }
export type Source = "profile"|"answers"|"resume"|"inferred"|"drafted";
export interface PlanItem { id: string; action: "fill"|"ask_user"|"leave"; value?: string|string[]|boolean;
  source?: Source; reason?: string; question?: string; }
export interface FillResult { id: string; ok: boolean; got?: unknown; error?: string; }
export interface FixAction { do: "click"|"type"|"key"|"wait_for"|"choose"; selector: string; text?: string; key?: string; timeout_ms?: number; }
export interface HelperRequest { id: number; type: string; [k: string]: unknown; }
export interface HelperResponse { id: number; ok: boolean; result?: unknown; error?: string; code?: string; reset_at?: string; }
