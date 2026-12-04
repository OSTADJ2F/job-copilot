"""The real background script (background.js) with a fake `chrome`: a fake helper answering by request type, frames that
answer scan / describe from the form each one shows, storage, and a fake panel port."""

FAKE_BACKGROUND_CHROME = """(replies) => {
  const on = (name) => ({ addListener: (f) => { (window.__on[name] ||= []).push(f); } });
  const helperListeners = [];
  window.__helperSays = (m) => helperListeners.forEach((f) => f(m));
  window.__on = {}; window.__posted = []; window.__toFrames = []; window.__pushes = []; window.__pageForms = {};
  window.__tagged = {};
  // a reply by type; {byUrl: {...}} picks one by the request's url; {delay} holds it; {error, code} fails it
  const answer = (m) => { let r = replies[m.type]; if (r && r.byUrl) r = r.byUrl[m.url]; if (r && r.byKey) r = r.byKey[m.key];
    if (Array.isArray(r)) r = r.length > 1 ? r.shift() : r[0];
    if (m.type === 'site_settings') r = m.get ? (r ?? {settings: {}}) : {host: m.host, auto_digest: m.auto_digest ?? true, auto_fill: m.auto_fill ?? true};
    if (m.type === 'model' && !m.get) r = {model: m.model};
    if (m.type === 'quick_values' && r === undefined) r = {items: []};   // a helper with no quick value for the form
    if (r === undefined) return;
    const result = m.type === 'fill_plan' && r === 'computed' ? {items: m.fields
      .filter((f) => !m.targets || m.targets.includes(f.id)).map((f) => ({id: f.id,
      action: f.kind === 'file' ? 'leave' : 'fill', value: 'v', source: 'profile'})), counts: {}} : r;
    const reply = r.error ? {id: m.id, ok: false, error: r.error, code: r.code, reset_at: r.reset_at} : {id: m.id, ok: true, result};
    setTimeout(() => helperListeners.forEach((f) => f(reply)), r.delay || 0); };
  // storage: what a restarted worker finds kept (window.__stored: session; window.__local: local), after __storageDelay ms
  const changed = [];
  const area = (name, key) => ({
    get: async (k) => { await new Promise((r) => setTimeout(r, window.__storageDelay || 0));
      const all = { ...(window[key] || {}) }; return typeof k === 'string' ? (k in all ? {[k]: all[k]} : {}) : all; },
    set: async (o) => { window[key] = { ...(window[key] || {}), ...o };
      const ch = Object.fromEntries(Object.entries(o).map(([k, v]) => [k, {newValue: v}])); changed.forEach((f) => f(ch, name)); },
    remove: async (k) => { if (window[key]) delete window[key][k]; } });
  const S = __jc.settings;
  window.__local = { settings: S.applyPatch(S.applyPatch(S.DEFAULTS, {scope: 'preset', preset: replies.__preset || 'auto'}),
    {scope: 'defaults', patch: {pageChanges: 'fill', ...(replies.__behaviour || {})}}), ...(window.__local || {}) };
  for (const [host, preset] of Object.entries(replies.__sites || {}))   // a preset per site
    window.__local.settings = S.applyPatch(window.__local.settings, {scope: 'preset', host, preset});
  for (const [host, patch] of Object.entries(replies.__sitePatch || {}))   // switches per site
    window.__local.settings = S.applyPatch(window.__local.settings, {scope: 'site', host, patch});
  window.__local.settings.migrated = !replies.__unmigrated;   // __unmigrated: the old site settings move over at start
  window.chrome = {
    runtime: { onMessage: on('message'), onConnect: on('connect'), lastError: undefined, id: 'jcext',
      getURL: (path) => 'chrome-extension://jcext/' + path,
      connectNative: () => ({ postMessage: (m) => { window.__posted.push(m); answer(m); },
        onMessage: { addListener: (f) => helperListeners.push(f) }, onDisconnect: on('nativeDisconnect') }) },
    sidePanel: { setPanelBehavior: () => Promise.resolve() },
    commands: { onCommand: on('command') },
    contextMenus: { create: (o, cb) => { (window.__menus ||= []).push(o); cb && cb(); }, removeAll: (cb) => { window.__menus = []; cb && cb(); },
      onClicked: on('menu') },
    action: { setBadgeText: () => Promise.resolve() },
    windows: { onFocusChanged: on('focus') },
    webNavigation: { onCommitted: on('committed') },
    storage: { session: area('session', '__stored'), local: area('local', '__local'),
      onChanged: { addListener: (f) => changed.push(f) } },
    tabs: { onActivated: on('activated'), onCreated: on('created'), onRemoved: on('removed'), onUpdated: on('updated'),
      query: async () => [{ id: 7, windowId: 1, active: true }],
      get: async (id) => ({ id, openerTabId: (window.__openerOf || {})[id] }),
      // the frames: scan and describe answer from the form the frame shows (__pageForms), fill fills, attach attaches
      sendMessage: async (tabId, cmd, opts) => {
        if (!opts) { (window.__resignals ||= []).push([tabId, cmd]); return true; }   // to every frame of the tab
        const f = window.__pageForms[opts.frameId];
        // the badges' marks go to their own list: the tests of the frames' commands do not see them
        if (cmd.kind === 'marks' || cmd.kind === 'launcher') { (window.__marks ||= []).push([tabId, opts.frameId, cmd]); return true; }
        if (cmd.kind !== 'scan' && cmd.kind !== 'describe') window.__toFrames.push([tabId, opts.frameId, cmd]);
        if (cmd.kind === 'read_page') return window.__readPage ?? null;
        if (cmd.kind === 'describe') return f ? {doc: f.doc, url: f.url, title: f.title || '', headings: [], text: f.text || '',
          jsonld: [], has_password: !!f.has_password} : null;
        if (cmd.kind === 'scan') {
          if (!f) return null;
          const seen = window.__tagged[opts.frameId + ':' + f.doc] ||= new Set();
          const fields = cmd.scope === 'fresh' ? f.fields.filter((x) => !seen.has(x.id)) : f.fields;
          for (const x of fields) seen.add(x.id);
          return {doc: f.doc, frame: opts.frameId, url: f.url, fields, has_password: !!f.has_password};
        }
        if (cmd.kind === 'fill') return cmd.items.map((i) => ({id: i.id, state: 'filled'}));
        if (cmd.kind === 'attach') return window.__attachReply ?? {ok: true, name: 'Sam Rivera - Resume.pdf', restored: []};
        return true; } },
  };
}"""
PANEL = """() => { const port = { name: 'panel', sender: { id: 'jcext', url: 'chrome-extension://jcext/panel.html' },
    postMessage: (m) => window.__pushes.push(m),
    onMessage: { addListener: (f) => { window.__panelSays = f; } }, onDisconnect: { addListener: () => {} } };
  window.__on.connect.forEach((f) => f(port)); window.__panelSays({kind: 'hello', windowId: 1}); }"""
# A content message from a frame. An old-style form message ({kind: 'form', doc, url, fields, has_password, text}) becomes
# what the content script does now: the frame shows that form and signals it (the background scans it on its command).
SAY = """([m, frameId, tabId]) => new Promise((reply) => {
  if (m.kind === 'form') {
    window.__pageForms[frameId] = m;
    const seen = window.__tagged[frameId + ':' + m.doc] || new Set();
    const kept = m.fields.filter((x) => seen.has(x.id)).length;
    m = {kind: 'signal', doc: m.doc, url: m.url, form: m.fields.length > 0, fields: m.fields.length,
      fresh: m.fields.length - kept, kept};
  }
  const r = window.__on.message[0](m, {tab: {id: tabId ?? 7, url: m.url}, frameId}, reply);
  if (r !== true) setTimeout(() => reply(null), 50); })"""
SIGNAL = """([m, frameId, tabId]) => new Promise((reply) => {
  window.__pageForms[frameId] = m;
  const seen = window.__tagged[frameId + ':' + m.doc] || new Set();
  const kept = m.fields.filter((x) => seen.has(x.id)).length;
  const s = {kind: 'signal', doc: m.doc, url: m.url, form: m.fields.length > 0, fields: m.fields.length,
    fresh: m.fields.length - kept, kept};
  window.__on.message[0](s, {tab: {id: tabId ?? 7, url: m.url}, frameId}, () => {}); setTimeout(() => reply(null), 50); })"""


def say_form(p, msg, frame, tab=7):
    """What the old content script's form message did: the frame shows the form; the background hears its signal."""
    p.evaluate(SIGNAL, [msg, frame, tab])
