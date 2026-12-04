import type { FieldRule } from "../../shared/settings";
import type { PanelCommand } from "../../shared/types";
import { Button } from "../../ui/components/Button";

/** The questions with a rule ("never fill", "always ask"), each with Remove: in Settings › Fields and in Answers. */
export function RuleList({ rules, send }: { rules: FieldRule[]; send: (c: PanelCommand) => void }) {
  if (!rules.length) return <p class="muted">None yet. "Never fill this question" in a field's menu adds one.</p>;
  return (
    <ul class="rules">
      {rules.map((r) => (
        <li>
          <span class="grow">{r.label} <span class="muted">— {r.action === "never" ? "never fill" : "always ask"}
            {r.site ? ` on ${r.site}` : " on every site"}</span></span>
          <Button kind="ghost" onClick={() => send({ kind: "settings_patch",
            patch: { scope: "rule", remove: { sig: r.sig, ...(r.site ? { site: r.site } : {}) } } })}>Remove</Button>
        </li>
      ))}
    </ul>
  );
}
