/** An on/off switch: a button with role switch (Space and Enter toggle it). */
export function Toggle({ checked, label, disabled, onChange }: { checked: boolean; label: string; disabled?: boolean; onChange: (on: boolean) => void }) {
  return (
    <button type="button" role="switch" class="toggle" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}>
      <span class="toggle-track" aria-hidden="true" />
      <span>{label}</span>
    </button>
  );
}
