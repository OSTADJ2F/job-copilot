import type { ComponentChildren } from "preact";

/** A notice across the panel: an error is announced at once (alert), the rest politely (status). */
export function Banner({ tone, children, action }: { tone?: "ok" | "warn" | "err"; children: ComponentChildren; action?: ComponentChildren }) {
  return (
    <div class={`banner${tone ? ` banner-${tone}` : ""}`} role={tone === "err" ? "alert" : "status"}>
      <div class="grow">{children}</div>
      {action}
    </div>
  );
}
