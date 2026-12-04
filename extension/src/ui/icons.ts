/** Icons as SVG path data on a 24-unit grid: the panel draws them with <Icon>, the page overlay with iconSvg. */
export type IconName = "idle" | "working" | "ready" | "filled" | "ask" | "failed" | "skipped" | "yours" | "left" | "download"
  | "copy" | "reveal" | "attach" | "file" | "menu" | "close" | "scan" | "stop" | "undo";

export const ICONS: Record<IconName, string> = {
  idle: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm0 2a6 6 0 1 1 0 12 6 6 0 0 1 0-12Z",
  working: "M12 3a9 9 0 1 0 9 9h-2a7 7 0 1 1-7-7V3Z",
  ready: "M12 3l2.4 5.6L20 11l-5.6 2.4L12 19l-2.4-5.6L4 11l5.6-2.4L12 3Z",
  filled: "M9.5 16.2 5.3 12l-1.4 1.4 5.6 5.6 11-11-1.4-1.4-9.6 9.6Z",
  ask: "M11 18h2v-2h-2v2Zm1-14a4 4 0 0 0-4 4h2a2 2 0 1 1 4 0c0 2-3 1.8-3 5h2c0-2.3 3-2.5 3-5a4 4 0 0 0-4-4Z",
  failed: "M11 7h2v6h-2V7Zm0 8h2v2h-2v-2ZM12 2 1 21h22L12 2Z",
  skipped: "M6 6h2v12H6V6Zm3.5 6 8.5 6V6l-8.5 6Z",
  yours: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm0 2c-4 0-8 2-8 5v1h16v-1c0-3-4-5-8-5Z",
  left: "M5 11h14v2H5v-2Z",
  download: "M11 4h2v8l3-3 1.4 1.4L12 15.8l-5.4-5.4L8 9l3 3V4ZM5 18h14v2H5v-2Z",
  copy: "M8 3h11v13h-2V5H8V3ZM5 7h10v14H5V7Zm2 2v10h6V9H7Z",
  reveal: "M4 5h6l2 2h8v12H4V5Zm2 4v8h12V9H6Z",
  attach: "M16.5 6v11.5a4.5 4.5 0 0 1-9 0V5a3 3 0 0 1 6 0v10.5a1.5 1.5 0 0 1-3 0V6H9v9.5a3 3 0 0 0 6 0V5a4.5 4.5 0 0 0-9 0v12.5a6 6 0 0 0 12 0V6h-1.5Z",
  file: "M6 2h8l6 6v14H6V2Zm7 1.5V9h5.5L13 3.5Z",
  menu: "M12 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4Zm0 2a2 2 0 1 0 0 4 2 2 0 0 0 0-4Zm0 6a2 2 0 1 0 0 4 2 2 0 0 0 0-4Z",
  close: "M18.3 5.7 12 12l6.3 6.3-1.4 1.4L10.6 13.4 4.3 19.7l-1.4-1.4L9.2 12 2.9 5.7l1.4-1.4 6.3 6.3 6.3-6.3 1.4 1.4Z",
  scan: "M4 4h5v2H6v3H4V4Zm11 0h5v5h-2V6h-3V4ZM4 15h2v3h3v2H4v-5Zm14 3v-3h2v5h-5v-2h3ZM7 11h10v2H7v-2Z",
  stop: "M6 6h12v12H6V6Z",
  undo: "M12.5 8c-2.6 0-5 1-6.9 2.6L2 7v9h9l-3.6-3.6A8 8 0 0 1 20 15.9l2.4-.8A10.5 10.5 0 0 0 12.5 8Z",
};

/** The icon as markup, for the page overlay (built from our own path data only). */
export function iconSvg(name: IconName, size = 16): string {
  return `<svg class="icon" width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">`
    + `<path d="${ICONS[name]}"/></svg>`;
}
