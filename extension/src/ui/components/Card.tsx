import type { ComponentChildren } from "preact";

export function Card({ title, actions, children, label }: { title?: string; actions?: ComponentChildren; label?: string; children?: ComponentChildren }) {
  return (
    <section class="card" aria-label={label ?? title}>
      {(title || actions) && <div class="card-head">{title && <h2>{title}</h2>}{actions}</div>}
      {children}
    </section>
  );
}
