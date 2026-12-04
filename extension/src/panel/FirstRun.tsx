/** The first-run card (spec §7.5): pick a mode, see the field icon, open settings. Nothing is set until the end; then
 *  the chosen preset and `onboarded` go to the background, and the card does not come back. */
import { useState } from "preact/hooks";
import { presetOf, type PresetName, type Settings } from "../shared/settings";
import { Button } from "../ui/components/Button";
import { Card } from "../ui/components/Card";
import { PRESET_CARDS } from "./settings/BehaviourSection";
import type { PanelConnection } from "./store";

const CHOICES = PRESET_CARDS.filter((p) => p.preset !== "off");

export function FirstRun({ settings, conn }: { settings: Settings; conn: PanelConnection }) {
  const now = presetOf(settings.defaults);
  const [step, setStep] = useState(1);
  const [preset, setPreset] = useState<PresetName>(now === "custom" || now === "off" ? "manual" : now);
  const [done, setDone] = useState(false);
  if (done) return null;
  const finish = (open: boolean) => {
    conn.send({ kind: "settings_patch", patch: { scope: "preset", preset } });
    conn.send({ kind: "settings_patch", patch: { scope: "onboarded" } });
    setDone(true);
    conn.setView(open ? "settings" : "page");
  };
  return (
    <div class="first-run">
      <Card title="Welcome to Job Copilot" label="Getting started">
        <p class="muted">Step {step} of 3</p>
        {step === 1 && (
          <>
            <p>How much should it do by itself? You can change this for any site later.</p>
            <div class="presets" role="radiogroup" aria-label="Mode">
              {CHOICES.map((p) => (
                <button type="button" role="radio" class="preset" aria-checked={preset === p.preset} aria-label={p.title}
                  onClick={() => setPreset(p.preset)}>
                  <strong>{p.title}</strong><span class="muted">{p.line}</span>
                </button>
              ))}
            </div>
          </>
        )}
        {step === 2 && (
          <p>On an application form, each field gets a small Job Copilot icon when you click into it. Click the icon to fill
            that field, skip it, or see where its value comes from.</p>
        )}
        {step === 3 && (
          <p>Every switch — what runs by itself, which fields are never filled, the icons, your documents — is in Settings,
            for all sites or just one.</p>
        )}
        <div class="card-row">
          {step > 1 && <Button kind="ghost" onClick={() => setStep(step - 1)}>Back</Button>}
          {step < 3 ? <Button kind="primary" onClick={() => setStep(step + 1)}>Next</Button> : (
            <>
              <Button kind="primary" onClick={() => finish(true)}>Open settings</Button>
              <Button kind="secondary" onClick={() => finish(false)}>Done</Button>
            </>
          )}
        </div>
      </Card>
    </div>
  );
}
