import type { AppJob, DescribeReply, DigestResult, PostingRef } from "../shared/types";

/*
 * Which job a tab applies for, in two stages (spec §5.6). Match is free and changes nothing: a posting this tab
 * digested itself, else the one its opener showed when it opened, else a saved job the helper finds (`link`). Start
 * is `start_application` for the match (the job becomes `applying`, and with `prepare` its résumé is tailored), and
 * when nothing matched and the caller allows it, a digest of the page itself first (a Claude call). Starts are
 * shared per key. A relink or Change drops a link in flight.
 */

export interface LinkDeps {
  ask(type: string, payload: object): Promise<unknown>;
  ownPosting(tabId: number): Promise<PostingRef | null>;
  openerPosting(tabId: number): Promise<PostingRef | null>;
  /** Start tailoring with the application (the site's `tailor` setting). */
  prepare(tabId: number): boolean;
  changed(tabId: number): void;
  linked?(tabId: number, job: AppJob): void;
  unlinked?(tabId: number): void;
}

interface Started { job_id: number; title?: string; company?: string; status?: string }
interface Tab {
  job?: AppJob;
  /** undefined: not matched yet; null: nothing matched. */
  match?: PostingRef | null;
  /** Bumped by relink and Change: a link in flight from before is dropped. */
  gen: number;
  starting?: { gen: number; done: Promise<AppJob | null> };
}

export class Linking {
  private tabs = new Map<number, Tab>();
  private starts = new Map<string, Promise<Started>>();

  constructor(private readonly deps: LinkDeps) {}

  private tab(tabId: number): Tab {
    let t = this.tabs.get(tabId);
    if (!t) this.tabs.set(tabId, (t = { gen: 0 }));
    return t;
  }

  /** Free and without effect: the tab's own posting, else its opener's, else the helper's `link`. */
  async match(tabId: number, page: DescribeReply): Promise<PostingRef | null> {
    const t = this.tab(tabId);
    const gen = t.gen;
    const ref = await this.deps.ownPosting(tabId) ?? await this.deps.openerPosting(tabId) ?? await this.helperLink(page);
    if (gen === t.gen) {
      t.match = ref;
      this.deps.changed(tabId);
    }
    return ref;
  }

  /** start_application for the match (with `prepare`, else as deps.prepare says); with no match and `allowDigest`, a
   *  digest of the page first.
   *  One start per tab at a time; a relink meanwhile drops it (null). Throws the helper's error. */
  start(tabId: number, page: DescribeReply, allowDigest: boolean, prepare?: boolean): Promise<AppJob | null> {
    const t = this.tab(tabId);
    if (t.job) return Promise.resolve(t.job);
    if (t.starting?.gen === t.gen) return t.starting.done;
    const gen = t.gen;
    const done = (async (): Promise<AppJob | null> => {
      let ref = t.match === undefined ? await this.match(tabId, page) : t.match;
      if (!ref && allowDigest) ref = await this.digestPage(page);
      if (!ref || gen !== t.gen) return null;
      const s = await this.startKey(ref.key, prepare ?? this.deps.prepare(tabId));
      if (gen !== t.gen) return null;
      const job: AppJob = { job_id: s.job_id, key: ref.key, title: s.title ?? ref.title, company: s.company ?? ref.company,
        ...(s.status ? { status: s.status } : {}) };
      t.job = job;
      t.match ??= ref;
      this.deps.changed(tabId);
      this.deps.linked?.(tabId, job);
      return job;
    })();
    t.starting = { gen, done };
    void done.finally(() => { if (t.starting?.done === done) t.starting = undefined; }).catch(() => {});
    return done;
  }

  job(tabId: number): AppJob | undefined { return this.tabs.get(tabId)?.job; }

  matched(tabId: number): PostingRef | undefined { return this.tabs.get(tabId)?.match ?? undefined; }

  /** The panel's Change: the tab applies for the job with this key from now on. A failed start keeps the old job (and
   *  `failed` hears why). */
  async change(tabId: number, key: string, failed?: (e: unknown) => void): Promise<"linked" | "failed" | "dropped"> {
    const t = this.tab(tabId);
    const was = t.job;
    t.job = undefined;
    t.gen++;
    const gen = t.gen;
    this.deps.unlinked?.(tabId);
    this.forgetStart(key);
    try {
      const s = await this.startKey(key, this.deps.prepare(tabId));
      if (gen !== t.gen) return "dropped";
      t.job = { job_id: s.job_id, key, title: s.title, company: s.company, ...(s.status ? { status: s.status } : {}) };
      t.match = { key, ...(s.title ? { title: s.title } : {}), ...(s.company ? { company: s.company } : {}) };
      this.deps.changed(tabId);
      this.deps.linked?.(tabId, t.job);
      return "linked";
    } catch (e) {
      if (gen !== t.gen) return "dropped";
      failed?.(e);
      t.job = was;
      this.deps.changed(tabId);
      return "failed";
    }
  }

  /** The tab read another posting, or went to another site: match and start again. */
  relink(tabId: number): void {
    const t = this.tabs.get(tabId);
    if (!t) return;
    const had = t.job !== undefined || t.match !== undefined;
    t.job = undefined;
    t.match = undefined;
    t.gen++;
    if (had) this.deps.unlinked?.(tabId);
    this.deps.changed(tabId);
  }

  /** The helper says the job's status is now `status`: each tab linked to it shows it; its start is asked again. */
  jobStatus(jobId: number, status: string): void {
    for (const [tabId, t] of this.tabs) {
      if (t.job?.job_id !== jobId) continue;
      this.forgetStart(t.job.key);
      t.job = { ...t.job, status };
      this.deps.changed(tabId);
    }
  }

  forgetStart(key: string): void { this.starts.delete(key); }

  remove(tabId: number): void { this.tabs.delete(tabId); }

  /** start_application once per key (an Apply click on the posting starts it before the form loads). */
  startKey(key: string, prepare = true): Promise<Started> {
    let p = this.starts.get(key);
    if (!p) {
      p = this.deps.ask("start_application", { key, prepare }) as Promise<Started>;
      this.starts.set(key, p);
      p.catch(() => this.starts.delete(key));
    }
    return p;
  }

  private async helperLink(page: DescribeReply): Promise<PostingRef | null> {
    const r = (await this.deps.ask("link", { url: page.url, title: page.title, headings: page.headings, text: page.text })) as
      { found?: boolean; key?: string; title?: string; company?: string };
    return r?.found && r.key ? { key: r.key, ...(r.title ? { title: r.title } : {}), ...(r.company ? { company: r.company } : {}) } : null;
  }

  private async digestPage(page: DescribeReply): Promise<PostingRef | null> {
    if (!page.text?.trim()) return null;   // nothing of the page's own besides the form: nothing to digest
    const r = (await this.deps.ask("digest", { url: page.url, text: page.text, jsonld: page.jsonld, selected_hint: null })) as DigestResult;
    return r?.found ? { key: r.key, title: r.digest?.title, company: r.digest?.company } : null;
  }
}
