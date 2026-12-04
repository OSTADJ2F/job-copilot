import type { Settings, UiSettings } from "../../shared/settings";
import type { PanelCommand } from "../../shared/types";
import { Segmented } from "../../ui/components/Segmented";
import { Toggle } from "../../ui/components/Toggle";
import { Row, Section } from "./common";

export function PageUiSection({ s, send }: { s: Settings; send: (c: PanelCommand) => void }) {
  const set = (patch: Partial<UiSettings>) => send({ kind: "settings_patch", patch: { scope: "ui", patch } });
  return (
    <Section title="On the page" keywords="icons badges launcher outlines colour color">
      <Row label="Field icons" hint="The small icon beside a field, to fill, skip or ask about it.">
        <Segmented label="Field icons" value={s.ui.badges} onChange={(v) => set({ badges: v })}
          options={[{ value: "focus", label: "On focus" }, { value: "always", label: "Always" }, { value: "off", label: "Off" }]} />
      </Row>
      <Row label="Icon side">
        <Segmented label="Icon side" value={s.ui.badgeSide} onChange={(v) => set({ badgeSide: v })}
          options={[{ value: "inside", label: "Inside the field" }, { value: "outside", label: "Outside" }]} />
      </Row>
      <Row label="Launcher" hint="The floating button that opens the panel and runs a scan.">
        <Toggle checked={s.ui.launcher} label="Show" onChange={(on) => set({ launcher: on })} />
      </Row>
      <Row label="Coloured outlines" hint="Green, amber and red around the fields the extension filled.">
        <Toggle checked={s.ui.outlines} label="Show" onChange={(on) => set({ outlines: on })} />
      </Row>
    </Section>
  );
}
