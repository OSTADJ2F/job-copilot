import { useState } from "preact/hooks";
import type { PanelPush } from "../shared/types";
import { Banner } from "../ui/components/Banner";
import { Button } from "../ui/components/Button";
import { EmptyState } from "../ui/components/EmptyState";
import { TextField } from "../ui/components/TextField";
import { Dock } from "./dock/Dock";
import { Header } from "./Header";
import type { PanelConnection, PanelStore, View } from "./store";

const TABS: { view: View; label: string }[] = [
  { view: "page", label: "Page" }, { view: "jobs", label: "Jobs" }, { view: "answers", label: "Answers" },
  { view: "settings", label: "Settings" },
];

/** The notices above the views: the helper is gone, the site is off, the tab is paused. */
function Notices({ push, conn }: { push: PanelPush; conn: PanelConnection }) {
  if (!push.connected) {
    return <Banner tone="err">Helper not connected — run <code>jf helper-install</code>, then reload the extension</Banner>;
  }
  if (push.host && push.behaviour && !push.behaviour.enabled) {
    return (
      <Banner action={<Button kind="primary"
        onClick={() => conn.send({ kind: "settings_patch", patch: { scope: "preset", host: push.host, preset: "manual" } })}>Turn on</Button>}>
        Job Copilot is off on {push.host}
      </Banner>
    );
  }
  if (push.paused) return <Banner tone="warn">Paused on this tab — nothing is read or filled until you resume.</Banner>;
  return null;
}

// The views until their own tasks build them (Page: 21-22, Settings: 23, Jobs: 24, Answers: 31).
function PageView() { return <EmptyState title="This page">Nothing to show for this page yet.</EmptyState>; }
function JobsView() { return <EmptyState title="Your jobs">Your saved jobs show here.</EmptyState>; }
function AnswersView() { return <EmptyState title="Your answers">The answers you saved show here.</EmptyState>; }
function SettingsView() {
  const [q, setQ] = useState("");
  return <div><TextField label="Find a setting" value={q} onInput={setQ} /></div>;
}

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
      <nav class="tabs" role="tablist" aria-label="Views" onKeyDown={pick}>
        {TABS.map((t) => (
          <button type="button" role="tab" id={`tab-${t.view}`} aria-selected={t.view === view} aria-controls="view"
            tabIndex={t.view === view ? 0 : -1} onClick={() => conn.setView(t.view)}>{t.label}</button>
        ))}
      </nav>
      <section id="view" class="view" role="tabpanel" aria-labelledby={`tab-${view}`}>
        {view === "page" ? <PageView /> : view === "jobs" ? <JobsView /> : view === "answers" ? <AnswersView /> : <SettingsView />}
      </section>
      <div id="dock" class="dock"><Dock push={push} conn={conn} /></div>
    </main>
  );
}
