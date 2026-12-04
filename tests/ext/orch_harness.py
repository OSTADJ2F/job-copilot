"""A fake helper and fake frames around the real Orchestrator, Ledger, Linking and policy (test bundle `__jc`)."""

HARNESS = """(cfg) => {
  const log = {asks: [], sent: [], order: [], logs: [], fills: [], attaches: []};
  window.__cfg = cfg; window.__log = log; window.__frames = {}; window.__aborted = new Set();
  const ask = async (type, payload) => {
    log.asks.push([type, payload]);
    if (type !== 'quick_values') log.order.push(type);   // a lookup with no Claude call: not part of the order tests check
    await (window.__cfg.gates || {})[type];
    let r = (window.__cfg.replies || {})[type];
    if (Array.isArray(r)) r = r.shift();
    if (r === undefined) throw Object.assign(new Error('internal: no reply for ' + type), {code: 'internal'});
    if (r.error) throw Object.assign(new Error(r.code + ': ' + r.error), {code: r.code});
    if (type === 'fill_plan' && r === 'computed') return {items: payload.fields
      .filter((f) => !payload.targets || payload.targets.includes(f.id)).map((f) => f.kind === 'file'
      ? {id: f.id, action: 'leave'} : (window.__cfg.questions || []).includes(f.label)
      ? {id: f.id, action: 'ask_user', question: f.label}
      : {id: f.id, action: 'fill', value: window.__cfg.value ?? 'v:' + f.label, source: 'profile'})};
    return r;
  };
  const tagged = {};   // "<frame>:<doc>" -> the field IDs a scan read
  // the frames: scan and describe answer from the form each one shows (__frames); fill fills (states / errors per ID);
  // anything else (attach, outline) answers __cfg.frames[kind]
  const toFrame = async (tab, frame, cmd) => {
    log.sent.push([tab, frame, cmd]);
    if (!['describe', 'scan', 'abort'].includes(cmd.kind)) log.order.push(cmd.kind);   // what the old session sent too
    if (cmd.kind === 'abort') { window.__aborted.add(cmd.run); return true; }
    const f = window.__frames[frame];
    if (cmd.kind === 'describe') return f ? {doc: f.doc, url: f.url, title: f.title || '', headings: f.headings || [],
      text: f.text || '', jsonld: [], has_password: !!f.has_password} : null;
    if (cmd.kind === 'scan') {
      if (!f) return null;
      const seen = tagged[frame + ':' + f.doc] ||= new Set();
      const fields = cmd.scope === 'fresh' ? f.fields.filter((x) => !seen.has(x.id))
        : cmd.scope && cmd.scope.id ? f.fields.filter((x) => x.id === cmd.scope.id) : f.fields;
      for (const x of fields) seen.add(x.id);
      return {doc: f.doc, frame, url: f.url, fields, has_password: !!f.has_password, ...(f.autofill ? {autofill: true} : {})};
    }
    if (cmd.kind === 'fill') {
      log.fills.push([frame, cmd.doc, cmd.items]);
      await window.__fillGate;
      if (!f || cmd.doc !== f.doc) return window.__cfg.goneIsNull ? null : [];
      return cmd.items.map((i) => window.__aborted.has(cmd.run) ? {id: i.id, state: 'stopped'}
        : {id: i.id, state: (window.__cfg.states || {})[i.id] || (i.action === 'fill' ? 'filled' : 'left'), before: '',
           ...((window.__cfg.errors || {})[i.id] || {})});
    }
    log.attaches.push([tab, frame, cmd]);
    const r = (window.__cfg.frames || {})[cmd.kind] ?? window.__cfg[cmd.kind];
    return typeof r === 'function' ? r(cmd) : r === undefined ? true : r;
  };
  const S = __jc.settings;
  window.__b = {...S.withPreset(S.DEFAULTS.defaults, cfg.preset || 'manual'), ...(cfg.behaviour || {})};
  window.__settings = S.clean(cfg.settings || {}); window.__host = 'acme.example.test';
  const ledger = new __jc.ledger.Ledger();
  const hooks = window.__hooks = {};
  const linking = new __jc.linking.Linking({ask, openerPosting: async () => null,
    ownPosting: async () => window.__cfg.own === undefined ? {key: 'url:a'} : window.__cfg.own,
    prepare: () => true, changed: () => {}, linked: (t, job) => hooks.linked?.(t, job),
    unlinked: (t) => hooks.unlinked?.(t)});
  window.__deps = {ask, toFrame, behaviour: () => window.__b, paused: () => !!window.__paused,
    skip: (t, e) => S.fieldRule(window.__settings, window.__host, e) === 'never',
    asks: (t, e) => S.fieldRule(window.__settings, window.__host, e) === 'ask',
    ledger, linking, changed: () => {}, log: (t, text, why) => log.logs.push([text, why]),
    beforeSuggest: (t, job, frames, paused) => hooks.beforeSuggest ? hooks.beforeSuggest(t, job, frames, paused) : Promise.resolve(),
    attachResume: (t) => hooks.attachResume ? hooks.attachResume(t) : Promise.resolve(),
    deliverCover: (t) => hooks.deliverCover ? hooks.deliverCover(t) : Promise.resolve()};
  window.__orch = new __jc.orch.Orchestrator(window.__deps);
  window.__ledger = ledger; window.__linking = linking; window.__ask = ask; window.__toFrame = toFrame;
  // the résumé and the cover letter, wired as background.ts wires them
  if (cfg.docs) {
    const resumes = new __jc.bgResume.Resumes({ask, send: toFrame, job: (t) => linking.job(t), frames: (t) => ledger.frames(t),
      amend: (t, fn) => window.__orch.amend(t, fn), changed: () => {},
      ready: (t) => void window.__orch.onEvent(t, {kind: 'resume_ready'}),
      restoreMode: () => window.__b.restoreAfterParser, keepSites: (t, ids) => window.__orch.setOwner(t, ids, 'site')});
    const fill = async (t, frame, doc, items) => { const r = await toFrame(t, frame, {kind: 'fill', doc, items}); return Array.isArray(r) ? r : null; };
    const covers = new __jc.bgCover.Covers({ask, fill, attach: (t, job, field, doc) => resumes.attachCover(t, job, field, doc),
      job: (t) => linking.job(t), frames: (t) => ledger.frames(t), changed: () => {}});
    hooks.linked = (t, job) => resumes.linked(t, job);
    hooks.beforeSuggest = (t, job, frames, paused) => { const b = window.__b;   // as background.ts wires it
      if (b.coverLetter === 'auto' && !paused) covers.onPlan(t, job, frames);
      return resumes.beforePlan(t, job, frames, b.attachResume === 'auto' && !paused); };
    hooks.attachResume = (t) => resumes.attachNow(t);
    hooks.deliverCover = (t) => covers.write(t);
    window.__resumes = resumes; window.__covers = covers;
    window.__view = (t) => covers.decorate(t, resumes.decorate(t, window.__orch.app(t)));
  } else {
    window.__view = (t) => window.__orch.app(t);
  }
  // a frame shows this form now, and signals what it looks like
  window.__show = (tab, frame, form) => {
    window.__frames[frame] = form;
    const seen = tagged[frame + ':' + form.doc] || new Set();
    const kept = form.fields.filter((x) => seen.has(x.id)).length;
    return window.__orch.onSignal(tab, frame, {kind: 'signal', doc: form.doc, url: form.url, form: form.fields.length > 0,
      fields: form.fields.length, fresh: form.fields.length - kept, kept});
  };
  window.__until = async (cond) => { for (let i = 0; !cond(); i++) { if (i > 400) throw new Error('timed out');
    await new Promise((r) => setTimeout(r, 5)); } };
}"""

STARTED = {"job_id": 42, "title": "Backend Developer", "company": "Acme"}
URL = "https://acme.example.test/apply"


def fld(fid, label=None, kind="text", options=None, value=""):
    f = {"id": fid, "frame": int(fid.split(":")[0]), "kind": kind, "label": label or f"Field {fid}", "required": False,
         "value": value}
    if options:
        f["options"] = options
    return f


def form(flds, doc="d0", pw=False, url=URL, text=""):
    return {"doc": doc, "url": url, "fields": flds, "has_password": pw, "title": "Backend Developer - Acme", "text": text}


def harness(page_for, preset="manual", replies=None, **cfg):
    p = page_for("plain_article.html")
    p.evaluate(HARNESS, {"preset": preset, "replies": {"start_application": STARTED, "fill_plan": "computed",
                                                       "link": {"found": False}, "quick_values": {"items": []}, **(replies or {})}, **cfg})
    return p


def on_form(p, tab, frame, msg, wait=True):
    """The old session's form message, as a frame showing that form and signalling it."""
    show(p, frame, msg, tab, wait)


def show(p, frame, f, tab=7, wait=True):
    if wait:
        p.evaluate("([t, n, m]) => __show(t, n, m)", [tab, frame, f])
    else:
        p.evaluate("([t, n, m]) => { window.__pending = __show(t, n, m); }", [tab, frame, f])


def cmd(p, c, tab=7):
    p.evaluate("([t, c]) => __orch.command(t, c)", [tab, c])


def sent(p, kind=None):
    return [[f, c] for _, f, c in p.evaluate("__log.sent") if kind is None or c["kind"] == kind]


def kinds(p):
    return [c["kind"] for _, _, c in p.evaluate("__log.sent")]


def asks(p, kind=None):
    return [a if kind else [t, a] for t, a in p.evaluate("__log.asks") if kind is None or t == kind]


def entries(p, tab=7):
    return {e["id"]: e for e in p.evaluate("(t) => __ledger.all(t)", tab)}


def filled_ids(p):
    return [[i["id"] for i in c["items"]] for _, c in sent(p, "fill")]
