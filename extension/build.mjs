import { build } from "esbuild";
import { cpSync, mkdirSync, readdirSync, rmSync } from "node:fs";

const common = { bundle: true, format: "iife", target: "chrome120", logLevel: "info", jsx: "automatic", jsxImportSource: "preact" };

if (process.argv.includes("--test")) {
  // dom: the content modules as window.__jc; content and background: the real scripts, run with a fake `chrome`;
  // panel: the Preact panel, mounted by the gallery (gallery.html), whose fake `chrome` replays canned pushes
  await build({
    ...common,
    entryPoints: { dom: "src/testing/dom-entry.ts", content: "src/content/index.ts", background: "src/background.ts",
      panel: "src/panel/main.tsx", gallery: "src/dev/gallery.ts" },
    outdir: "test-dist",
  });
} else {
  rmSync("dist", { recursive: true, force: true });
  mkdirSync("dist", { recursive: true });
  await build({
    ...common,
    entryPoints: { background: "src/background.ts", content: "src/content/index.ts", panel: "src/panel/main.tsx" },
    outdir: "dist",
  });
  cpSync("manifest.json", "dist/manifest.json");
  for (const f of readdirSync("static")) cpSync(`static/${f}`, `dist/${f}`);
  cpSync("src/ui/tokens.css", "dist/tokens.css");
}
