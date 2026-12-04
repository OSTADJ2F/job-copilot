import type { IconName } from "../icons";
import { Icon } from "./Icon";

/** A button that shows only an icon; `label` is its accessible name and tooltip. */
export function IconButton({ icon, label, disabled, onClick }: { icon: IconName; label: string; disabled?: boolean; onClick?: () => void }) {
  return (
    <button type="button" class="icon-btn" aria-label={label} title={label} disabled={disabled} onClick={() => onClick?.()}>
      <Icon name={icon} />
    </button>
  );
}
