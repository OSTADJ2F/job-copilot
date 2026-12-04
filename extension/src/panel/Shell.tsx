import { EmptyState } from "../ui/components/EmptyState";
import { Dock } from "./dock/Dock";
import { FirstRun } from "./FirstRun";
import { Header } from "./Header";
import { Notices } from "./states";
import { JobsView } from "./views/JobsView";
import { PageView } from "./views/PageView";
import { SettingsView } from "./views/SettingsView";
import type { PanelConnection, PanelStore, View } from "./store";

const TABS: { view: View; label: string }[] = [
  { view: "page", label: "Page" }, { view: "jobs", label: "Jobs" }, { view: "answers", label: "Answers" },
  { view: "settings", label: "Settings" },
];

// The Answers view until Task 31 builds it.
function AnswersView() { return <EmptyState title="Your answers">The answers you saved show here.</EmptyState>; }

export function Shell({ store, conn }: { store: PanelStore; conn: PanelConnection }) {
  const { push, view } = store;
  const pick = (e: KeyboardEvent) => {          // the arrow keys move between the tabs
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const i = (TABS.findIndex((t) => t.view === view) + step + TABS.length) % TABS.length;
    conn.setView(TABS[i].view);
    (document.getElementById(`tab-${TABS[i].view}`) as HTMLButtonElement | null)?.focus();
  };
  return (
    <main id="app" data-connected={String(push.connected)}>
      <Header push={push} conn={conn} />
      <Notices push={push} conn={conn} />
      {push.settings && !push.settings.onboarded && <FirstRun settings={push.settings} conn={conn} />}
      <nav class="tabs" role="tablist" aria-label="Views" onKeyDown={pick}>
        {TABS.map((t) => (
          <button type="button" role="tab" id={`tab-${t.view}`} aria-selected={t.view === view} aria-controls="view"
            tabIndex={t.view === view ? 0 : -1} onClick={() => conn.setView(t.view)}>{t.label}</button>
        ))}
      </nav>
      <section id="view" class="view" role="tabpanel" aria-labelledby={`tab-${view}`}>
        {view === "page" ? <PageView push={push} conn={conn} /> : view === "jobs" ? <JobsView conn={conn} /> : view === "answers" ? <AnswersView /> : <SettingsView push={push} conn={conn} />}
      </section>
      <div id="dock" class="dock"><Dock push={push} conn={conn} /></div>
    </main>
  );
}
