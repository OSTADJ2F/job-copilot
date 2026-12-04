import { useEffect, useState } from "preact/hooks";
import type { DocKind, DocView, PanelCommand } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { Chip } from "../../ui/components/Chip";
import { Icon } from "../../ui/components/Icon";
import { IconButton } from "../../ui/components/IconButton";
import { Menu } from "../../ui/components/Menu";
import type { PanelConnection } from "../store";
import { download, loadFile, onDragStart } from "./files";

export const TITLES: Record<DocKind, string> = { base: "Résumé", tailored: "Tailored résumé", cover: "Cover letter" };

export const size = (n: number): string => n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${Math.round(n / 1024)} KB`
  : `${(n / 1024 / 1024).toFixed(1)} MB`;

const RUNNING: Record<DocKind, string> = { base: "Preparing your résumé…", tailored: "Tailoring…", cover: "Writing the letter…" };

export interface TileProps {
  which: DocKind; doc: DocView; jobId?: number; tabId?: number; own: boolean; connected: boolean; conn: PanelConnection;
  pickJob: () => void;
}

/** One document of the dock: a ready one drags as a PDF file, opens, downloads, copies its path, shows in its
 *  folder, attaches to the form; the others say what comes next. */
export function Tile({ which, doc, jobId, tabId, own, connected, conn, pickJob }: TileProps) {
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | undefined>();
  const [note, setNote] = useState<string | undefined>();
  const ready = doc.state === "ready";
  useEffect(() => {          // loaded as soon as the tile shows it, and again for a new version
    if (!ready) return;
    let live = true;
    setError(undefined);
    loadFile(conn.call, which, jobId, doc).then((f) => { if (live) setFile(f); },
      (e: Error) => { if (live) setError(e.message); });
    return () => { live = false; };
  }, [ready, doc.version, jobId]);
  const [url, setUrl] = useState<string | undefined>();
  useEffect(() => {
    if (!file) return;
    const u = URL.createObjectURL(file);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);
  const send = (c: PanelCommand) => conn.send(c);
  const title = TITLES[which];
  const say = (text: string) => { setNote(text); setTimeout(() => setNote(undefined), 2500); };

  if (!ready) {
    let body;
    if (doc.state === "running") body = <span class="muted">{RUNNING[which]}</span>;
    else if (doc.state === "failed") {
      const retry = which === "tailored" ? (own && tabId !== undefined ? () => send({ kind: "resume_retry", tabId }) : undefined)
        : which === "cover" ? (own && tabId !== undefined ? () => send({ kind: "cover_write", tabId }) : undefined)
        : () => send({ kind: "docs_load" });
      body = <><span class="error">{doc.error ?? "It failed."}</span>{retry && <Button kind="ghost" onClick={retry}>Retry</Button>}</>;
    } else if (doc.state === "unknown") {
      body = <span class="muted">{connected ? "Loading…" : "Helper not connected"}</span>;
    } else if (which === "base") {
      body = <span class="muted">No résumé yet — run /job-setup</span>;
    } else if (jobId === undefined) {
      body = <Button kind="ghost" onClick={pickJob}>Pick a job</Button>;
    } else if (which === "tailored") {
      body = <><span class="muted">Not tailored yet</span>
        {own && tabId !== undefined && <Button kind="ghost" onClick={() => send({ kind: "resume_retry", tabId })}>Tailor now</Button>}</>;
    } else {
      body = <><span class="muted">No letter yet</span>
        {own && tabId !== undefined && <Button kind="ghost" onClick={() => send({ kind: "cover_write", tabId })}>Write one</Button>}</>;
    }
    return <div class="tile" role="group" aria-label={title}><div class="tile-title">{title}</div><div class="tile-body">{body}</div></div>;
  }

  const meta = [doc.note, doc.bytes !== undefined ? size(doc.bytes) : undefined].filter(Boolean).join(" · ");
  const docx = async () => {
    try { download(await loadFile(conn.call, which, jobId, doc, "docx")); } catch (e) { setError((e as Error).message); }
  };
  return (
    <div class="tile" role="group" aria-label={title} draggable={!!file}
      title={file ? "Drag onto the page's upload box, or to your desktop" : "Loading the file…"}
      onDragStart={(e) => { if (file) onDragStart(e, file); }}>
      <div class="tile-title">
        <Icon name="file" />
        <span class="grow">{title}</span>
        {doc.inForm && <Chip tone="ok" title="The form's file field holds this one">In the form ✓</Chip>}
      </div>
      <div class="tile-body">
        {url ? <a href={url} target="_blank" rel="noopener" class="tile-name">{doc.name}</a> : <span class="tile-name">{doc.name}</span>}
        {meta && <div class="muted tile-meta">{meta}</div>}
        {error && <div class="error">{error}</div>}
        {note && <div class="muted" role="status">{note}</div>}
      </div>
      <div class="tile-actions">
        <IconButton icon="download" label={`Download ${title.toLowerCase()}`} disabled={!file} onClick={() => file && download(file)} />
        <IconButton icon="copy" label={`Copy the path of ${title.toLowerCase()}`} disabled={!doc.path}
          onClick={() => { if (doc.path) navigator.clipboard.writeText(doc.path).then(() => say("Path copied"), () => say("Couldn't copy")); }} />
        <IconButton icon="reveal" label={`Show ${title.toLowerCase()} in its folder`} disabled={!connected}
          onClick={() => send({ kind: "doc_reveal", which, ...(which === "base" || jobId === undefined ? {} : { job_id: jobId }) })} />
        {doc.attach && tabId !== undefined && (
          <Button kind="secondary" icon="attach" onClick={() => send({ kind: "doc_attach", tabId, which })}>Attach</Button>
        )}
        {which !== "cover" && (
          <Menu iconOnly label={`More for ${title.toLowerCase()}`} items={[{ label: "Get .docx instead", onSelect: () => void docx() }]}>
            <Icon name="menu" />
          </Menu>
        )}
      </div>
    </div>
  );
}
