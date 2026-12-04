import { useLayoutEffect, useRef, useState } from "preact/hooks";
import type { EntryView, PanelCommand, Source, UserCommand, Value } from "../../shared/types";
import type { IconName } from "../../ui/icons";
import { Chip } from "../../ui/components/Chip";
import { Icon } from "../../ui/components/Icon";
import { Menu, type MenuItem } from "../../ui/components/Menu";

export const SOURCE: Record<Source, string> = { profile: "Profile", answers: "Saved answer", resume: "Résumé",
  inferred: "Inferred", drafted: "Drafted" };

/** A value as one line of text. */
export function valueText(v: Value | undefined): string {
  if (v === undefined) return "";
  if (typeof v === "boolean") return v ? "Checked" : "Unchecked";
  return Array.isArray(v) ? v.join(", ") : v;
}

function stateOf(e: EntryView): { icon: IconName; text: string } {
  if (e.owner === "user") return { icon: "yours", text: "Yours — kept" };
  if (e.skipped) return { icon: "skipped", text: "Skipped" };
  switch (e.status) {
    case "filled": return { icon: "filled", text: "Filled" };
    case "failed": return { icon: "failed", text: "Didn't fill" };
    case "left": return { icon: "left", text: "Left alone" };
    case "question": return { icon: "ask", text: "Needs your answer" };
    case "suggesting": case "filling": return { icon: "working", text: e.status === "filling" ? "Filling" : "Suggesting" };
    case "suggested": return { icon: "ready", text: "Ready" };
    default: return { icon: "idle", text: "Not suggested yet" };
  }
}

/** The editor for a value: a select for a field with options, checkboxes for a checkbox group, a yes/no for a
 *  checkbox, else a text box. Enter (or Save) keeps it; Escape cancels. */
function Editor({ e, save, cancel }: { e: EntryView; save: (v: Value) => void; cancel: () => void }) {
  const first = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => { first.current?.focus(); }, []);   // at once: the value button it replaces held focus
  const opts = e.options ?? [];
  const [text, setText] = useState(typeof e.value === "string" ? e.value : "");
  const [list, setList] = useState<string[]>(Array.isArray(e.value) ? e.value : []);
  const [on, setOn] = useState(e.value === true);
  const keys = (ev: KeyboardEvent) => { if (ev.key === "Escape") { ev.preventDefault(); cancel(); } };
  let control, value: Value;
  if (e.kind === "checkbox_group" && opts.length) {
    value = opts.filter((o) => list.includes(o));
    control = <div class="checks">{opts.map((o, i) => (
      <label class="checkbox"><input type="checkbox" ref={i === 0 ? (el) => { first.current = el; } : undefined}
        checked={list.includes(o)} onChange={(ev) => {
          const c = (ev.currentTarget as HTMLInputElement).checked;
          setList(opts.filter((x) => x === o ? c : list.includes(x)));
        }} /><span>{o}</span></label>))}</div>;
  } else if (e.kind === "checkbox") {
    value = on;
    control = <select aria-label={`Value for ${e.label}`} ref={(el) => { first.current = el; }} value={on ? "yes" : "no"}
      onChange={(ev) => setOn((ev.currentTarget as HTMLSelectElement).value === "yes")}>
      <option value="yes">Checked</option><option value="no">Unchecked</option></select>;
  } else if (opts.length) {
    value = text;
    control = <select aria-label={`Value for ${e.label}`} ref={(el) => { first.current = el; }} value={opts.includes(text) ? text : ""}
      onChange={(ev) => setText((ev.currentTarget as HTMLSelectElement).value)}>
      <option value="">Choose…</option>{opts.map((o) => <option value={o}>{o}</option>)}</select>;
  } else if (e.kind === "textarea" || e.kind === "contenteditable") {
    value = text;
    control = <textarea aria-label={`Value for ${e.label}`} ref={(el) => { first.current = el; }} value={text}
      onInput={(ev) => setText((ev.currentTarget as HTMLTextAreaElement).value)} />;
  } else {
    value = text;
    control = <input type="text" aria-label={`Value for ${e.label}`} ref={(el) => { first.current = el; }} value={text}
      onInput={(ev) => setText((ev.currentTarget as HTMLInputElement).value)}
      onKeyDown={(ev) => { if (ev.key === "Enter") save(value); }} />;
  }
  const empty = typeof value === "string" ? !value.trim() : Array.isArray(value) ? !value.length : false;
  return (
    <div class="editor" onKeyDown={keys}>
      {control}
      <button type="button" class="btn btn-primary" disabled={empty} onClick={() => save(value)}>Save</button>
      <button type="button" class="btn btn-ghost" onClick={cancel}>Cancel</button>
    </div>
  );
}

export interface RowProps {
  e: EntryView; tabId: number; send: (c: PanelCommand) => void;
}

/** One field of the form: tick, label, value (click to edit), where the value came from, its state, and its menu. */
export function FieldRow({ e, tabId, send }: RowProps) {
  const [editing, setEditing] = useState(false);
  const [why, setWhy] = useState(false);
  const cmd = (action: UserCommand["action"], extra: Partial<UserCommand> = {}) =>
    send({ kind: "cmd", tabId, action, ids: [e.id], ...extra });
  const st = stateOf(e);
  const mine = e.owner === "user";
  const grey = e.status === "left" || e.skipped;
  const left = e.status === "left";   // left alone on purpose (a secret, the site's own value): never filled from here
  const tickable = !mine && !left && e.kind !== "file";
  const items: MenuItem[] = [
    ...(left ? [] : [{ label: "Fill", disabled: mine || e.value === undefined, onSelect: () => cmd("fill") }]),
    e.skipped ? { label: "Include", onSelect: () => cmd("include") } : { label: "Skip", onSelect: () => cmd("skip") },
    ...(e.status === "filled" ? [{ label: "Undo", onSelect: () => cmd("undo") }] : []),
    ...(mine || left || e.kind === "file" ? [] : [{ label: "Edit value", onSelect: () => setEditing(true) }]),
    { label: "Scroll to field", onSelect: () => send({ kind: "scroll_to", tabId, frame: e.frame, id: e.id }) },
    // a rule for the question (kept by its signature), written where the field is known; the field is skipped or asked now
    { label: "Never fill this question on this site", onSelect: () => cmd("never", { site: true }) },
    { label: "Never fill this question anywhere", onSelect: () => cmd("never") },
    ...(mine || left || e.kind === "file" ? [] : [{ label: "Always ask me", onSelect: () => cmd("ask_always") }]),
    ...(e.source || e.reason ? [{ label: why ? "Hide why" : "Why this value", onSelect: () => setWhy(!why) }] : []),
  ];
  let value;
  if (mine) value = <span class="muted">Yours — kept</span>;
  else if (editing && !left) value = <Editor e={e} cancel={() => setEditing(false)}
    save={(v) => { setEditing(false); send({ kind: "cmd", tabId, action: "edit", ids: [e.id], value: v }); }} />;
  else if (e.status === "left") value = <span class="muted">{e.leftWhy ?? "Left alone"}</span>;
  else {
    const text = valueText(e.value);
    value = (
      <>
        {e.owner === "site" && e.status !== "filled" && <span class="muted site-note">Site's value differs · suggests </span>}
        {e.kind === "file" ? <span class="muted">{text || "—"}</span>
          : <button type="button" class="value" title="Click to edit" aria-label={`Edit ${e.label}: ${text || "no value"}`}
            onClick={() => setEditing(true)}>{text || <span class="muted">—</span>}</button>}
      </>
    );
  }
  return (
    <div class={`field-row${grey ? " grey" : ""}`} role="group" aria-label={e.label} data-id={e.id}>
      <div class="field-main">
        {tickable ? (
          <input type="checkbox" class="tick" aria-label={`Select ${e.label}`} checked={e.selected && !e.skipped}
            onChange={(ev) => cmd((ev.currentTarget as HTMLInputElement).checked ? "select" : "unselect")} />
        ) : <span class="tick-space" />}
        <span class="field-label" title={e.section ? `${e.section} › ${e.label}` : e.label}>{e.label}{e.required ? " *" : ""}</span>
        <span class="field-value">{value}</span>
        {e.source && !mine && e.status !== "left" && (
          <Chip tone={e.source === "inferred" || e.source === "drafted" ? "warn" : undefined}>
            {e.edited ? "Edited" : SOURCE[e.source]}</Chip>
        )}
        <span class={`state state-${st.icon}`} title={st.text} role="img" aria-label={st.text}><Icon name={st.icon} /></span>
        <Menu iconOnly label={`More for ${e.label}`} items={items}><Icon name="menu" /></Menu>
      </div>
      {e.error && <div class="error field-error">{e.error}</div>}
      {why && <div class="muted why">{e.source ? `From your ${SOURCE[e.source].toLowerCase()}. ` : ""}{e.reason ?? ""}</div>}
    </div>
  );
}
