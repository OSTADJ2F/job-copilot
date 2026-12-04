import type { DocKind, DocView, FilePart, PanelCommand } from "../../shared/types";

/*
 * The dock's files in the panel's memory: each ready document is fetched in parts as soon as its tile shows it (or
 * its version changes), and kept, so a drag (which cannot wait) has the File at hand, even while the helper is gone.
 */

type Call = (make: (rid: number) => PanelCommand) => Promise<unknown>;

const cache = new Map<string, { version: string; file: Promise<File> }>();

function bytesOf(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function fetchFile(call: Call, which: DocKind, jobId: number | undefined, format: "pdf" | "docx"): Promise<File> {
  for (let attempt = 0; attempt < 3; attempt++) {
    const ask = (part: number) => call((rid) => ({ kind: "doc_file", rid, which, format, part,
      ...(jobId === undefined ? {} : { job_id: jobId }) })) as Promise<FilePart>;
    const first = await ask(0);
    const parts = [first.b64];
    let same = true;
    for (let i = 1; i < first.parts; i++) {
      const p = await ask(i);
      if (p.version !== first.version) { same = false; break; }   // the file changed meanwhile: start again
      parts.push(p.b64);
    }
    if (same) return new File([bytesOf(parts.join("")) as BlobPart], first.name, { type: first.mime });
  }
  throw new Error("the file keeps changing; try again");
}

/** The document as a File: fetched once per version and format; a new version replaces the old one. */
export function loadFile(call: Call, which: DocKind, jobId: number | undefined, doc: DocView,
  format: "pdf" | "docx" = "pdf"): Promise<File> {
  const key = `${which}:${jobId ?? ""}:${format}`, version = doc.version ?? "";
  const hit = cache.get(key);
  if (hit && hit.version === version) return hit.file;
  const file = fetchFile(call, which, jobId, format);
  cache.set(key, { version, file });
  file.catch(() => { if (cache.get(key)?.file === file) cache.delete(key); });   // asked again next time
  return file;
}

/** A drag of the tile carries the file itself (for a page's upload box) and a DownloadURL (for the desktop). */
export function onDragStart(e: DragEvent, file: File): void {
  const dt = e.dataTransfer;
  if (!dt) return;
  dt.items.add(file);
  dt.setData("DownloadURL", `${file.type}:${file.name}:${URL.createObjectURL(file)}`);
  dt.setData("text/plain", file.name);
  dt.effectAllowed = "copy";
}

/** Saves the file as a normal download under its upload-ready name. */
export function download(file: File): void {
  const url = URL.createObjectURL(file);
  const a = document.createElement("a");
  a.href = url;
  a.download = file.name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
