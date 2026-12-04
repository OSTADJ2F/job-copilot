import type { Field, TabError } from "../shared/types";
import type { HelperError } from "./requests";

export function toTabError(e: unknown): TabError {
  const err = e as HelperError;
  const code = err.code ?? (err.message === "helper_disconnected" ? "helper_disconnected" : "internal");
  return { code, message: err.message, ...(err.reset_at ? { reset_at: err.reset_at } : {}) };
}

/** Every frame's fields, top frame first. */
export function unionFields(frames: Map<number, { fields: Field[] }>): Field[] {
  return [...frames].sort(([a], [b]) => a - b).flatMap(([, m]) => m.fields);
}

/** A web page's host, lowercased; empty for anything but an http(s) page (chrome://, the extension's own pages, files). */
export function hostOf(url: string | undefined): string {
  try {
    const u = new URL(url ?? "");
    return u.protocol === "http:" || u.protocol === "https:" ? u.hostname.toLowerCase() : "";
  } catch { return ""; }
}
