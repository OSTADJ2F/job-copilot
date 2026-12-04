import type { ComponentChildren } from "preact";
import { useState } from "preact/hooks";

/** A titled box. `collapsible`: its title is a button that hides and shows the body (open at first unless
 *  `startOpen` is false). */
export function Card({ title, actions, children, label, collapsible, startOpen = true }: {
  title?: string; actions?: ComponentChildren; label?: string; children?: ComponentChildren; collapsible?: boolean; startOpen?: boolean;
}) {
  const [open, setOpen] = useState(startOpen);
  const shown = !collapsible || open;
  return (
    <section class="card" aria-label={label ?? title}>
      {(title || actions) && (
        <div class="card-head">
          {title && (collapsible
            ? <h2><button type="button" class="card-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>{title}</button></h2>
            : <h2>{title}</h2>)}
          {shown && actions}
        </div>
      )}
      {shown && children}
    </section>
  );
}
