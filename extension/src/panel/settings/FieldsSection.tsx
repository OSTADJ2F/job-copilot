import { CATEGORIES, type Category, type Settings } from "../../shared/settings";
import type { PanelCommand } from "../../shared/types";
import { Segmented } from "../../ui/components/Segmented";
import { GROUPS } from "../cards/FormCard";
import { Row, Section } from "./common";
import { RuleList } from "./RuleList";

const TITLE = Object.fromEntries(GROUPS.map((g) => [g.category, g.title])) as Record<Category, string>;

export function FieldsSection({ s, send }: { s: Settings; send: (c: PanelCommand) => void }) {
  return (
    <Section title="Fields" keywords="categories skip fill never ask rules questions equal opportunity salary">
      <p class="muted">A skipped kind of field starts unticked on every form; you can still fill one by hand.</p>
      {CATEGORIES.map((c) => (
        <Row label={TITLE[c] ?? c}>
          <Segmented label={TITLE[c] ?? c} value={s.categories[c]}
            onChange={(v) => send({ kind: "settings_patch", patch: { scope: "categories", patch: { [c]: v } } })}
            options={[{ value: "fill", label: "Fill" }, { value: "skip", label: "Skip" }]} />
        </Row>
      ))}
      <h3>Questions with a rule</h3>
      <RuleList rules={s.rules} send={send} />
    </Section>
  );
}
