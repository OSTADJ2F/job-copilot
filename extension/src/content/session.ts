import type { FormMessage, ItemResult, PlanItem } from "../shared/types";
import { autofillStep, isApplicationForm, isPosting, onBoard } from "./detect";
import { applyItems, DOC, type Ask } from "./fill";
import { norm } from "./labels";
import { formFreeText, headingsOf, jsonLd } from "./pagetext";
import { formSignals, hasPassword, snapshotFields } from "./snapshot";

/*
 * The content side of an application session, one per frame. Once the frame holds an application form, its
 * fields go to the background ({kind: "form"}), and again whenever the page settles with a different set of
 * field IDs (the next page of a multi-step form), or with no fields once the form is gone. Off the job boards a
 * frame that held a form keeps counting while it shows any field (a short later step). The background answers
 * with plan items, which `fill` applies. Nothing here clicks anything: the session only reacts to what the
 * page and the user do.
 */

export const QUIET_MS = 1500;
export const CAP_MS = 10000;
/** `start`: count from now, as if the tree had just changed (so a page that never changes settles too). `all`:
 *  attribute and text changes count too. */
export interface SettleOptions { quietMs?: number; capMs?: number; start?: boolean; all?: boolean }

/**
 * Calls `onSettle` once the element tree has stopped changing: no childList change for `quietMs`, or `capMs`
 * after the first change of a burst. Attribute changes never count (the snapshot writes data-jc-*) unless `all`,
 * nor changes made while `busy()` (a snapshot or a fill running), so the session can't feed itself; nor does a
 * settle that falls while busy. Returns stop.
 */
export function watchSettle(doc: Document, onSettle: () => void, busy: () => boolean,
  { quietMs = QUIET_MS, capMs = CAP_MS, start = false, all = false }: SettleOptions = {}): () => void {
  let first = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const fire = (): void => {
    timer = undefined;
    first = 0;
    if (!busy()) onSettle();   // a settle that falls in a snapshot or a fill is theirs (a fill looks again after)
  };
  const changed = (): void => {
    const now = Date.now();
    first ||= now;
    clearTimeout(timer);
    timer = setTimeout(fire, Math.max(0, Math.min(quietMs, first + capMs - now)));
  };
  const obs = new MutationObserver(() => { if (!busy()) changed(); });
  obs.observe(doc, { childList: true, subtree: true, ...(all ? { attributes: true, characterData: true } : {}) });
  if (start) changed();
  return () => { obs.disconnect(); clearTimeout(timer); };
}

/** Resolves once the page has settled (watchSettle), counting from now. */
export function settled(doc: Document, opts: SettleOptions = {}): Promise<void> {
  return new Promise((resolve) => {
    const stop = watchSettle(doc, () => { stop(); resolve(); }, () => false, { ...opts, start: true });
  });
}

export interface SessionPort {
  /** This frame's ID (the background knows it), asked for only once a form is found. */
  frame(): Promise<number>;
  send(m: FormMessage): void;
}

export class FormSession {
  private active = false;   // this document has held an application form
  private sent = "";        // the field IDs last sent, sorted
  private busy = 0;
  private lock: Promise<unknown> = Promise.resolve();   // reads and fills take turns
  private reading: Promise<void> | null = null;          // a read waiting for its turn or running
  private again = false;
  private stopWatch = (): void => {};

  constructor(private readonly doc: Document, private readonly port: SessionPort, private readonly opts: SettleOptions = {}) {}

  /** Watches the page; the first read waits one quiet period too, so a page still rendering is read once and a
   *  posting on the same page has gone for its digest first (linking then waits for that digest). */
  start(): void {
    this.stopWatch = watchSettle(this.doc, () => void this.check(), () => this.busy > 0, this.opts);
    setTimeout(() => void this.check(), this.opts.quietMs ?? QUIET_MS);
  }

  stop(): void {
    this.stopWatch();
  }

  /** Reads the form again. Reads and fills take turns, so a combobox probe and a fill never overlap; a request
   *  while a read waits or runs reads once more after it. */
  check(): Promise<void> {
    if (this.reading) {
      this.again = true;
      return this.reading;
    }
    this.reading = this.turn(async () => {
      do {
        this.again = false;
        await this.read().catch((e) => console.debug("Job Copilot: reading the form failed", e));
      } while (this.again);
    }).finally(() => { this.reading = null; });
    return this.reading;
  }

  /** Applies plan items made for document `doc` (in its turn), then looks again once the page settles, for
   *  fields the fill revealed. */
  fill(items: PlanItem[], ask?: Ask, doc?: string): Promise<ItemResult[]> {
    return this.run(() => applyItems(items, { ask, doc }));
  }

  /** Other work on the form (a fill, attaching the résumé) in its turn, then looks again once the page settles. */
  async run<T>(work: () => Promise<T>): Promise<T> {
    try {
      return await this.turn(() => this.during(work));
    } finally {
      setTimeout(() => void this.check(), this.opts.quietMs ?? QUIET_MS);
    }
  }

  private turn<T>(work: () => Promise<T>): Promise<T> {
    const run = this.lock.then(work);
    this.lock = run.catch(() => undefined);
    return run;
  }

  /** Sends the form's fields when their IDs changed; a form that went away (a dialog closed) is sent once with
   *  no fields, so the background lets it go. */
  private async read(): Promise<void> {
    const url = this.doc.location.href;
    const form = isApplicationForm(this.doc, url) || (this.active && !onBoard(url) && formSignals(this.doc).fields > 0);
    if (!form && !this.sent) return;
    this.active ||= form;
    const frame = await this.port.frame();
    const fields = form ? await this.during(() => snapshotFields(this.doc, frame)) : [];
    const ids = fields.map((f) => f.id).sort().join(" ");
    if (ids === this.sent) return;
    this.sent = ids;
    this.port.send({ kind: "form", doc: DOC, frame, url, fields, has_password: hasPassword(this.doc),
      title: this.doc.title, headings: headingsOf(this.doc), text: formFreeText(this.doc), jsonld: jsonLd(this.doc),
      autofill: autofillStep(this.doc) });
  }

  private async during<T>(work: () => Promise<T>): Promise<T> {
    this.busy++;
    try {
      return await work();
    } finally {
      this.busy--;
    }
  }
}

const APPLY = /\bapply\b/i;
const CLICKABLE = "a, button, [role=button], input[type=submit], input[type=button]";
/** A toggle (a search filter pill, a tab, a checkbox): it says "Easy Apply" but applies to nothing. */
const TOGGLE = "[aria-pressed], [aria-checked], [role=switch], [role=checkbox], [role=radio], [role=tab], "
  + "[role=menuitemcheckbox], [role=menuitemradio], [role=option]";
/** The site's own chrome: search, toolbars, navigation, and the page's banner (a header outside the content). */
const CHROME = "[role=search], [role=toolbar], [role=navigation], [role=banner], nav";
const CONTENT = "main, article, section, aside, [role=main], [role=dialog], [role=article]";

function inChrome(el: Element): boolean {
  if (el.closest(CHROME)) return true;
  for (let h = el.closest("header"); h; h = h.parentElement?.closest("header") ?? null) {
    if (!h.parentElement?.closest(CONTENT)) return true;   // the page's banner, not a posting's own header
  }
  return false;
}

/** On a job posting, reports the user's click on a link or button reading "apply" (capture phase), never a toggle
 *  or a control in the site's search, toolbars, navigation or banner. The click itself goes on untouched: nothing is
 *  prevented or changed. Returns stop. */
export function watchApplyClicks(doc: Document, report: () => void): () => void {
  const onClick = (e: Event): void => {
    if (!e.isTrusted || !(e.target instanceof Element)) return;
    const hit = e.target.closest<HTMLElement>(CLICKABLE);
    if (!hit || hit.closest(TOGGLE) || inChrome(hit)) return;
    const words = norm(hit.innerText || (hit as HTMLInputElement).value || hit.getAttribute("aria-label"));
    if (words.length <= 60 && APPLY.test(words) && isPosting(doc, doc.location.href)) report();
  };
  doc.addEventListener("click", onClick, true);
  return () => doc.removeEventListener("click", onClick, true);
}
