import { resolve, type Behaviour, type Settings } from "../../shared/settings";
import type { PanelCommand } from "../../shared/types";
import { Segmented } from "../../ui/components/Segmented";
import { behaviourPatch, MODE_OPTIONS, Row, Section, type Scope } from "./common";

export function DocumentsSection({ s, scope, send }: { s: Settings; scope: Scope; send: (c: PanelCommand) => void }) {
  const b: Behaviour = scope.kind === "all" ? s.defaults : resolve(s, scope.host);
  const set = (patch: Partial<Behaviour>) => send(behaviourPatch(scope, patch));
  return (
    <Section title="Documents" label="Document settings" keywords="resume résumé tailor attach cover letter parser restore">
      <Row label="Tailor the résumé" hint="For each job: by itself when you save it or start applying, or when you ask.">
        <Segmented label="Tailor the résumé" value={b.tailor} onChange={(v) => set({ tailor: v })} options={MODE_OPTIONS} />
      </Row>
      <Row label="Attach the résumé" hint="Into the form's résumé field, when it is empty.">
        <Segmented label="Attach the résumé" value={b.attachResume} onChange={(v) => set({ attachResume: v })} options={MODE_OPTIONS} />
      </Row>
      <Row label="Cover letter" hint="Written and put in the form's cover letter field.">
        <Segmented label="Cover letter" value={b.coverLetter} onChange={(v) => set({ coverLetter: v })} options={MODE_OPTIONS} />
      </Row>
      <Row label="After a résumé parser" hint="When a site rewrites fields from your résumé, put back what was filled?">
        <Segmented label="After a résumé parser" value={b.restoreAfterParser} onChange={(v) => set({ restoreAfterParser: v })}
          options={[{ value: "ask", label: "Ask" }, { value: "always", label: "Always" }, { value: "never", label: "Never" }]} />
      </Row>
    </Section>
  );
}
