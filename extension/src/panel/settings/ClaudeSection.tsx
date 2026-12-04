import { isClaudeModel, type PanelCommand, type PanelPush } from "../../shared/types";
import { localTime } from "../views/PageView";
import { Row, Section } from "./common";

export function ClaudeSection({ push, send }: { push: PanelPush; send: (c: PanelCommand) => void }) {
  return (
    <Section title="Claude" keywords="model sonnet haiku usage limit pause">
      <Row label="Model" hint="Every task uses it: reading postings, suggesting values, tailoring, letters.">
        {push.connected && push.model ? (
          <select aria-label="Claude model" value={push.model}
            onChange={(e) => { const v = (e.currentTarget as HTMLSelectElement).value; if (isClaudeModel(v)) send({ kind: "model_set", model: v }); }}>
            <option value="sonnet">Sonnet (recommended)</option><option value="haiku">Haiku</option>
          </select>
        ) : <span class="muted">{push.connected ? "Asking the helper…" : "Helper not connected"}</span>}
      </Row>
      <Row label="Usage limit">
        <span class={push.pausedUntil !== undefined ? "warn-text" : "muted"}>
          {push.pausedUntil !== undefined ? `Reached — automatic reading paused until ${localTime(push.pausedUntil)}` : "Not reached"}</span>
      </Row>
    </Section>
  );
}
