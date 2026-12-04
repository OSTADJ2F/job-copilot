import type { ComponentChildren } from "preact";

/** A row of a list: what it is (grows), then its controls. */
export function ListRow({ children, end }: { children: ComponentChildren; end?: ComponentChildren }) {
  return <div class="list-row"><div class="grow">{children}</div>{end}</div>;
}
