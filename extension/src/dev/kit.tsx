/** The component kit as the gallery shows it (gallery.html?kit=1): one of each control, wired to window.__kit so a
 *  test can see what the keyboard did. */
import { render } from "preact";
import { useState } from "preact/hooks";
import { Button } from "../ui/components/Button";
import { Checkbox } from "../ui/components/Checkbox";
import { Menu } from "../ui/components/Menu";
import { Segmented } from "../ui/components/Segmented";
import { Toggle } from "../ui/components/Toggle";

declare global { interface Window { __kit: { clicks: number; picked: string[] } } }

function Kit() {
  const [on, setOn] = useState(false);
  const [box, setBox] = useState(false);
  const [seg, setSeg] = useState<"one" | "two" | "three">("one");
  const pick = (label: string) => () => { window.__kit.picked.push(label); };
  return (
    <div>
      <Button kind="primary" onClick={() => { window.__kit.clicks++; }}>Kit button</Button>
      <Toggle checked={on} label="Kit toggle" onChange={setOn} />
      <Checkbox checked={box} label="Kit checkbox" onChange={setBox} />
      <Segmented label="Kit choice" value={seg} onChange={setSeg}
        options={[{ value: "one", label: "One" }, { value: "two", label: "Two" }, { value: "three", label: "Three" }]} />
      <Menu label="Kit menu" items={[{ label: "First", onSelect: pick("First") }, { label: "Second", onSelect: pick("Second") }]} />
    </div>
  );
}

export function mountKit(where: HTMLElement): void {
  window.__kit = { clicks: 0, picked: [] };
  render(<Kit />, where);
}
