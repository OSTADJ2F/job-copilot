import { useState } from "preact/hooks";
import type { Category } from "../../shared/settings";
import type { AppQuestion, EntryView, FormView, PanelCommand, PanelPush, UserCommand } from "../../shared/types";
import { Button } from "../../ui/components/Button";
import { HELPER_OFF } from "../states";
import { Card } from "../../ui/components/Card";
import { Menu } from "../../ui/components/Menu";
import { ProgressBar } from "../../ui/components/ProgressBar";
import { Segmented } from "../../ui/components/Segmented";
import { FieldRow } from "./FieldRow";
import { draftKey, keepDrafts, QuestionRow } from "./QuestionRow";

export const GROUPS: { category: Category; title: string }[] = [
  { category: "contact", title: "Contact" }, { category: "work_auth", title: "Work authorization" },
  { category: "experience", title: "Experience" }, { category: "education", title: "Education" },
  { category: "question", title: "Questions" }, { category: "salary", title: "Salary" },
  { category: "eeo", title: "Equal opportunity" }, { category: "document", title: "Documents" },
  { category: "consent", title: "Consent" }, { category: "other", title: "Other" },
];

type Filter = "all" | "ready" | "needs" | "filled" | "skipped";

export const isNeeds = (e: EntryView) => e.owner !== "user" && !e.skipped && (e.status === "question" || e.status === "failed");
export const isReady = (e: EntryView) => e.owner !== "user" && !e.skipped && e.status === "suggested";
export const isFilled = (e: EntryView) => e.owner !== "user" && e.status === "filled";
export const isSkipped = (e: EntryView) => e.skipped || e.status === "left" || e.owner === "user";
const TEST: Record<Filter, (e: EntryView) => boolean> = { all: () => true, ready: isReady, needs: isNeeds, filled: isFilled, skipped: isSkipped };

/** What Fill selected writes: ticked fields with a value, never the user's nor (unasked) the site's. */
export const fillable = (e: EntryView) => e.selected && !e.skipped && e.value !== undefined
  && (e.status === "suggested" || e.status === "failed") && (e.owner === "none" || e.owner === "extension");

const RUN: Record<string, string> = { scan: "Reading the form", suggest: "Suggesting", fill: "Filling" };

const questionOf = (e: EntryView): AppQuestion =>
  ({ id: e.id, frame: e.frame, kind: e.kind, question: e.question ?? e.label, ...(e.options ? { options: e.options } : {}) });

/** The form on the page as a list (spec §7.1). */
export function FormCard({ push, send }: { push: PanelPush; send: (c: PanelCommand) => void }) {
  const [filter, setFilter] = useState<Filter>("all");
  const tabId = push.tabId, f: FormView | null | undefined = push.form;
  if (tabId === undefined || !push.host || !push.behaviour?.enabled) return null;
  const cmd = (action: UserCommand["action"], extra: Partial<UserCommand> = {}) => send({ kind: "cmd", tabId, action, ...extra });

  if (!f || (!f.scanned && !f.run)) {
    const found = !!f?.found;
    return (
      <Card title="Form" collapsible>
        <div class="form-empty">
          <span class="grow">{found ? `Form found · ${f!.fields} field${f!.fields === 1 ? "" : "s"}` : "No form on this page"}</span>
          <Button kind={found ? "primary" : "secondary"} icon="scan" onClick={() => cmd("scan")}>{found ? "Scan" : "Scan anyway"}</Button>
        </div>
      </Card>
    );
  }

  const entries = f.entries;
  const busy = !!f.run && !f.run.paused;
  const n = entries.filter(fillable).length;
  const answering = new Set(push.app?.answering ?? []);
  keepDrafts(new Set(entries.filter((e) => e.status === "question").map((e) => draftKey(questionOf(e)))));
  const count = (k: Filter) => entries.filter(TEST[k]).length;
  const shown = entries.filter(TEST[filter]);
  const known = new Set(GROUPS.map((g) => g.category));
  return (
    <Card title="Form" collapsible>
      <div class="form-actions">
        <Button kind="secondary" icon="scan" disabled={busy} onClick={() => cmd("scan")}>Scan</Button>
        <Button kind="secondary" disabled={busy || !push.connected} title={push.connected ? undefined : HELPER_OFF}
          onClick={() => cmd("suggest")}>Suggest</Button>
        <div class="split">
          <Button kind="primary" disabled={busy || !n} onClick={() => cmd("fill_selected")}>{`Fill selected (${n})`}</Button>
          <Menu iconOnly label="More ways to fill" items={[
            { label: "Fill all", disabled: busy, onSelect: () => cmd("fill_all") },
            { label: "Replace values the site prefilled", disabled: busy, onSelect: () => cmd("fill_all", { replaceSite: true }) },
          ]}>▾</Menu>
        </div>
        <Button kind="ghost" icon="undo" disabled={busy || f.lastRun === undefined} onClick={() => cmd("undo_last")}>Undo</Button>
      </div>
      {f.run && (
        <div class="form-run">
          <ProgressBar value={f.run.done} max={f.run.total} label={`${RUN[f.run.kind] ?? "Working"} ${f.run.done} / ${f.run.total}`} />
          <span class="grow muted">{f.run.paused ? `Paused at ${f.run.done} / ${f.run.total}` : `${RUN[f.run.kind] ?? "Working"} ${f.run.done} / ${f.run.total}`}</span>
          <Button kind={f.run.paused ? "primary" : "danger"} icon={f.run.paused ? undefined : "stop"}
            onClick={() => cmd(f.run!.paused ? "resume" : "stop")}>{f.run.paused ? "Resume" : "Stop"}</Button>
        </div>
      )}
      {f.fresh > 0 && (
        <div class="banner banner-warn" role="status">
          <span class="grow">{`${f.fresh} new field${f.fresh === 1 ? "" : "s"} on the page`}</span>
          <Button kind="secondary" disabled={busy} onClick={() => cmd("scan_fresh")}>Scan new</Button>
        </div>
      )}
      <Segmented label="Show" value={filter} onChange={setFilter} options={[
        { value: "all", label: `All ${count("all")}` }, { value: "ready", label: `Ready ${count("ready")}` },
        { value: "needs", label: `Needs you ${count("needs")}` }, { value: "filled", label: `Filled ${count("filled")}` },
        { value: "skipped", label: `Skipped ${count("skipped")}` },
      ]} />
      {!shown.length && <p class="muted">{entries.length ? "Nothing here." : "No fields read yet."}</p>}
      {GROUPS.map((g) => {
        const rows = shown.filter((e) => e.category === g.category || (g.category === "other" && !known.has(e.category)));
        if (!rows.length) return null;
        const tickable = rows.filter((e) => e.owner !== "user" && e.status !== "left" && e.kind !== "file" && e.status !== "question");
        const all = tickable.length > 0 && tickable.every((e) => e.selected && !e.skipped);
        return (
          <div class="group" role="group" aria-label={g.title} key={g.category}>
            <div class="group-head">
              <span class="grow">{g.title}</span>
              {tickable.length > 0 && (
                <label class="checkbox"><input type="checkbox" checked={all} aria-label={`Select all ${g.title}`}
                  onChange={() => cmd(all ? "unselect" : "select", { ids: tickable.map((e) => e.id) })} /><span>all</span></label>
              )}
            </div>
            {rows.map((e) => e.status === "question" && e.owner !== "user" && !e.skipped
              ? <QuestionRow key={e.id} q={questionOf(e)} tabId={tabId} busy={answering.has(e.id)} send={send} />
              : <FieldRow key={e.id} e={e} tabId={tabId} send={send} />)}
          </div>
        );
      })}
    </Card>
  );
}
