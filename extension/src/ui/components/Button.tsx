import type { ComponentChildren } from "preact";
import type { IconName } from "../icons";
import { Icon } from "./Icon";

export interface ButtonProps {
  kind?: "primary" | "secondary" | "ghost" | "danger";
  icon?: IconName;
  disabled?: boolean;
  /** Says why a disabled button can't be used, or what it does. */
  title?: string;
  onClick?: () => void;
  children: ComponentChildren;
}

export function Button({ kind = "secondary", icon, disabled, title, onClick, children }: ButtonProps) {
  return (
    <button type="button" class={`btn btn-${kind}`} disabled={disabled} title={title} onClick={() => onClick?.()}>
      {icon && <Icon name={icon} />}
      {children}
    </button>
  );
}
