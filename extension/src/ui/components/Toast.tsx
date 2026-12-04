import { IconButton } from "./IconButton";

export function Toast({ text, onClose }: { text: string; onClose: () => void }) {
  return (
    <div class="toast" role="status">
      <span class="grow">{text}</span>
      <IconButton icon="close" label="Dismiss" onClick={onClose} />
    </div>
  );
}
