/** The Preact panel: the shell over the store. */
import { render } from "preact";
import { useEffect, useState } from "preact/hooks";
import { Shell } from "./Shell";
import { connect, type PanelConnection, type PanelStore } from "./store";

function App() {
  const [store, setStore] = useState<PanelStore>({ push: { state: null, connected: true }, view: "page" });
  const [conn, setConn] = useState<PanelConnection | null>(null);
  useEffect(() => { setConn(connect(setStore)); }, []);
  if (!conn) return <main id="app" data-connected="true" />;
  return <Shell store={store} conn={conn} />;
}

render(<App />, document.getElementById("root") ?? document.body);
