import type { ComponentChildren } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";

export interface MenuItem { label: string; checked?: boolean; disabled?: boolean; onSelect: () => void }

/** A button that opens a list of actions. The arrow keys move through it; Escape, a pick or a click outside closes it,
 *  and the focus goes back to the button. */
export function Menu({ label, items, children, title, iconOnly }:
  { label: string; items: MenuItem[]; title?: string; children?: ComponentChildren; iconOnly?: boolean }) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const buttons = () => [...(list.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])];
  const close = (refocus = true) => { setOpen(false); if (refocus) trigger.current?.focus(); };
  useLayoutEffect(() => { if (open) buttons()[0]?.focus(); }, [open]);   // at once, so a key right after lands in the list
  useEffect(() => {
    if (!open) return;
    const outside = (e: MouseEvent) => {
      if (!(e.target instanceof Node) || !list.current?.parentElement?.contains(e.target)) close(false);
    };
    document.addEventListener("mousedown", outside);
    return () => document.removeEventListener("mousedown", outside);
  }, [open]);
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); return; }
    const step = e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const all = buttons();
    const i = all.indexOf(document.activeElement as HTMLButtonElement);
    all[(i + step + all.length) % all.length]?.focus();
  };
  return (
    <div class="menu" onKeyDown={keys}>
      <button type="button" class={iconOnly ? "icon-btn" : "btn btn-secondary"} ref={trigger} aria-haspopup="menu"
        aria-expanded={open} title={title ?? (iconOnly ? label : undefined)} aria-label={iconOnly ? label : undefined}
        onClick={() => setOpen(!open)}>{children ?? label}</button>
      {open && (
        <ul class="menu-list" role="menu" aria-label={label} ref={list}>
          {items.map((it) => (
            <li role="none">
              <button type="button" role={it.checked === undefined ? "menuitem" : "menuitemradio"} aria-checked={it.checked}
                disabled={it.disabled} onClick={() => { close(); it.onSelect(); }}>{it.label}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
