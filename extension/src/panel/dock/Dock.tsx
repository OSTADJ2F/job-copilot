import { useEffect, useRef, useState } from "preact/hooks";
import type { DocKind, DocsView, PanelPush } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { JobPicker } from "../JobPicker";
import type { PanelConnection } from "../store";
import { Tile } from "./Tile";

const KINDS: DocKind[] = ["base", "tailored", "cover"];
const SHORT: Record<DocKind, string> = { base: "Résumé", tailored: "Tailored", cover: "Cover" };
const EMPTY: DocsView = { base: { state: "unknown" }, tailored: { state: "none" }, cover: { state: "none" } };

/** The Documents dock, under every view: the three files, one action away. It keeps the documents it last had when a
 *  push carries none (the files it holds stay usable), collapses to one line, and never unmounts. */
export function Dock({ push, conn }: { push: PanelPush; conn: PanelConnection }) {
  const kept = useRef<DocsView>(EMPTY);
  if (push.docs) kept.current = push.docs;
  const docs = kept.current;
  const [open, setOpen] = useState(true);
  const [picking, setPicking] = useState(false);
  useEffect(() => { conn.send({ kind: "docs_load" }); }, []);
  const job = docs.jobId === undefined ? "" : [docs.title, docs.company].filter(Boolean).join(" · ") || `job ${docs.jobId}`;
  const pickJob = () => { setOpen(true); setPicking(true); };
  return (
    <section class="dock-box" aria-label="Documents">
      <div class="dock-head">
        <button type="button" class="dock-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Documents" : `Documents: ${KINDS.filter((k) => docs[k].state === "ready").map((k) => SHORT[k]).join(" · ") || "none ready"}`}
        </button>
        {open && <span class="muted grow dock-job">{job ? `for ${job}` : ""}{docs.pinned ? " (pinned)" : ""}</span>}
        {open && <Button kind="ghost" title="Show another job's documents" onClick={() => setPicking(!picking)}>▾</Button>}
      </div>
      {open && picking && (
        <JobPicker title="Show documents for" conn={conn} close={() => setPicking(false)}
          pick={(j) => conn.send({ kind: "docs_load", pin: j.id })}
          extra={docs.pinned ? <Button kind="ghost" onClick={() => { conn.send({ kind: "docs_load", pin: null }); setPicking(false); }}>
            This tab's job</Button> : undefined} />
      )}
      {open && (
        <div class="tiles">
          {KINDS.map((k) => (
            <Tile key={k} which={k} doc={docs[k]} jobId={docs.jobId} tabId={push.tabId} own={!!docs.own}
              connected={push.connected} conn={conn} pickJob={pickJob} />
          ))}
        </div>
      )}
      {open && <p class="muted dock-hint">Drag a file onto the page's upload box or to your desktop.</p>}
    </section>
  );
}
