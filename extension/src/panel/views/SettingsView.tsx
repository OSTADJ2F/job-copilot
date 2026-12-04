import { useEffect, useState } from "preact/hooks";
import type { PanelPush } from "../../shared/types";
import { TextField } from "../../ui/components/TextField";
import { BehaviourSection } from "../settings/BehaviourSection";
import { ClaudeSection } from "../settings/ClaudeSection";
import type { Scope } from "../settings/common";
import { DataSection } from "../settings/DataSection";
import { DocumentsSection } from "../settings/DocumentsSection";
import { FieldsSection } from "../settings/FieldsSection";
import { PageUiSection } from "../settings/PageUiSection";
import { ShortcutsSection } from "../settings/ShortcutsSection";
import type { PanelConnection } from "../store";

/** Every behaviour is a setting (spec §7.4), for all sites or the tab's site; each control sends one patch. */
export function SettingsView({ push, conn }: { push: PanelPush; conn: PanelConnection }) {
  const [q, setQ] = useState("");
  const [scope, setScope] = useState<Scope>({ kind: "all" });
  const host = push.host || undefined;
  useEffect(() => { if (scope.kind === "site" && scope.host !== host) setScope({ kind: "all" }); }, [host]);
  const s = push.settings;
  const send = conn.send;
  const find = q.trim().toLowerCase();
  return (
    <div class="settings-view" data-find={find}>
      <TextField label="Find a setting" value={q} onInput={setQ} />
      {!s ? <p class="muted">Loading settings…</p> : (
        <div class="settings-sections" ref={(el) => {
          if (!el) return;
          for (const sec of el.querySelectorAll<HTMLElement>(".settings-section")) {
            sec.hidden = !!find && !(sec.dataset.keywords ?? "").includes(find) && !sec.textContent?.toLowerCase().includes(find);
          }
        }}>
          <BehaviourSection s={s} scope={scope} setScope={setScope} host={host} send={send} />
          <PageUiSection s={s} send={send} />
          <FieldsSection s={s} send={send} />
          <DocumentsSection s={s} scope={scope} send={send} />
          <ClaudeSection push={push} send={send} />
          <ShortcutsSection />
          <DataSection push={push} s={s} send={send} />
        </div>
      )}
    </div>
  );
}
