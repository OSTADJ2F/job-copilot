/** The Preact panel. Task 17 lays the foundation: connect to the background, say hello with the window, keep the
 *  last push and render the app root. The shell (Task 18) replaces the body. */
import { render } from "preact";
import { useEffect, useState } from "preact/hooks";
import type { PanelCommand, PanelPush } from "../shared/types";

function App() {
  const [push, setPush] = useState<PanelPush>({ state: null, connected: true });
  useEffect(() => {
    const port = chrome.runtime.connect({ name: "panel" });
    chrome.windows.getCurrent().then((w) => {
      if (w.id !== undefined) port.postMessage({ kind: "hello", windowId: w.id } satisfies PanelCommand);
    });
    port.onMessage.addListener((m: PanelPush | { kind?: string }) => {
      if ("connected" in m) setPush(m as PanelPush);
    });
    return () => port.disconnect();
  }, []);
  return <main id="app" data-connected={String(push.connected)} />;
}

render(<App />, document.getElementById("root") ?? document.body);
