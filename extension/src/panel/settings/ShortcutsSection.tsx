import { Button } from "../../ui/components/Button";
import { Section } from "./common";

const SHORTCUTS: [string, string][] = [["Scan the page", "Alt+Shift+S"], ["Fill the focused field", "Alt+Shift+F"],
  ["Fill the selected fields", "Alt+Shift+A"], ["Stop, or resume a stopped fill", "Alt+Shift+X"]];

export function ShortcutsSection() {
  const open = () => { (chrome as unknown as { tabs?: typeof chrome.tabs }).tabs?.create({ url: "chrome://extensions/shortcuts" }); };
  return (
    <Section title="Shortcuts" keywords="keyboard keys shortcut">
      <table class="shortcuts"><tbody>
        {SHORTCUTS.map(([what, keys]) => <tr><td>{what}</td><td><kbd>{keys}</kbd></td></tr>)}
      </tbody></table>
      <Button kind="ghost" onClick={open}>Change them in Chrome</Button>
    </Section>
  );
}
