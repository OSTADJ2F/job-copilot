/** A labelled text box (or text area with `multiline`); the value is the caller's. */
export function TextField({ label, value, multiline, placeholder, onInput }:
  { label: string; value: string; multiline?: boolean; placeholder?: string; onInput: (v: string) => void }) {
  const input = (e: Event) => onInput((e.currentTarget as HTMLInputElement | HTMLTextAreaElement).value);
  return (
    <label class="field">
      <span>{label}</span>
      {multiline ? <textarea value={value} placeholder={placeholder} onInput={input} />
        : <input type="text" value={value} placeholder={placeholder} onInput={input} />}
    </label>
  );
}
