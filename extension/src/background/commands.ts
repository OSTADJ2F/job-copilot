/*
 * Keyboard shortcuts and the right-click menu (spec §6.4). Shortcuts (chrome.commands, remappable at
 * chrome://extensions/shortcuts): Scan this page · Fill the focused field · Fill selected · Stop or pause. The menu, on
 * an editable element: Fill this field · Skip this field · Never fill this question. Nothing happens on a site that is
 * Off. Both go through the same user commands as the panel and the badges.
 */
import type { UserCommand } from "../shared/types";

export interface CommandDeps {
  command(tabId: number, c: UserCommand): Promise<void>;
  /** The field the keyboard focus is in (tagged if no scan has read it yet), in whichever frame has the focus. */
  focusedField(tabId: number): Promise<{ frame: number; id: string } | null>;
  /** The field the user last right-clicked in this frame (tagged if needed). */
  contextField(tabId: number, frame: number): Promise<string | null>;
  /** Stop: a running fill pauses, a paused one resumes. */
  stop(tabId: number): Promise<void>;
  /** The tab's site is on. */
  enabled(tabId: number): boolean;
  activeTab(): Promise<number | undefined>;
}

export const MENU = { fill: "jc-fill", skip: "jc-skip", never: "jc-never" } as const;
const MENU_ITEMS: [string, string][] = [[MENU.fill, "Fill this field"], [MENU.skip, "Skip this field"], [MENU.never, "Never fill this question"]];

/** What a shortcut does, by its name in the manifest. */
export async function runShortcut(name: string, tabId: number | undefined, d: CommandDeps): Promise<void> {
  const id = tabId ?? await d.activeTab();
  if (id === undefined || !d.enabled(id)) return;
  switch (name) {
    case "scan-page": return d.command(id, { action: "scan" });
    case "fill-selected": return d.command(id, { action: "fill_selected" });
    case "stop": return d.stop(id);
    case "fill-focused": {
      const f = await d.focusedField(id);
      if (f) await d.command(id, { action: "fill", ids: [f.id], frame: f.frame });
      return;
    }
  }
}

/** What a right-click menu item does, for the field under it. */
export async function runMenu(item: string, tabId: number | undefined, frame: number, d: CommandDeps): Promise<void> {
  if (tabId === undefined || !d.enabled(tabId)) return;
  const action: UserCommand["action"] | undefined = item === MENU.fill ? "fill" : item === MENU.skip ? "skip" : item === MENU.never ? "never" : undefined;
  if (!action) return;
  const id = await d.contextField(tabId, frame);
  if (id) await d.command(tabId, { action, ids: [id], frame });
}

/** Listens for the shortcuts and makes the right-click menu (again, at every start of the worker). */
export function wireCommands(d: CommandDeps): void {
  chrome.commands?.onCommand?.addListener((name, tab) => { void runShortcut(name, tab?.id, d).catch(() => {}); });
  const menus = chrome.contextMenus;
  if (!menus) return;
  const make = () => { for (const [id, title] of MENU_ITEMS) menus.create({ id, title, contexts: ["editable"] }, () => void chrome.runtime.lastError); };
  try { void Promise.resolve(menus.removeAll(make)).catch(() => {}); } catch { /* no menus here */ }
  menus.onClicked?.addListener((info, tab) => { void runMenu(String(info.menuItemId), tab?.id, info.frameId ?? 0, d).catch(() => {}); });
}
