import { useRef } from "preact/hooks";

export interface SegmentedOption<T extends string> { value: T; label: string; title?: string }

/** One of a few choices, side by side: a radio group. Tab reaches the chosen one; the arrow keys move and choose. */
export function Segmented<T extends string>({ options, value, label, onChange }:
  { options: SegmentedOption<T>[]; value: T; label: string; onChange: (v: T) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const at = Math.max(0, options.findIndex((o) => o.value === value));
  const move = (e: KeyboardEvent) => {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = (at + step + options.length) % options.length;
    onChange(options[next].value);
    (box.current?.querySelectorAll("button")[next] as HTMLButtonElement | undefined)?.focus();
  };
  return (
    <div class="segmented" role="radiogroup" aria-label={label} ref={box} onKeyDown={move}>
      {options.map((o, i) => (
        <button type="button" role="radio" aria-checked={i === at} tabIndex={i === at ? 0 : -1} title={o.title}
          onClick={() => onChange(o.value)}>{o.label}</button>
      ))}
    </div>
  );
}
