import type { ComponentChildren } from "preact";

export function Chip({ tone, children, title }: { tone?: "ok" | "warn" | "err"; title?: string; children: ComponentChildren }) {
  return <span class={`chip${tone ? ` chip-${tone}` : ""}`} title={title}>{children}</span>;
}
