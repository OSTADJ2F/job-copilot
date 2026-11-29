// Reads every fillable control on an application page into plain field records.
// Runs inside the page (Playwright evaluate). Returns [{key, label, type, required, options, selector}].
// Password inputs are never read: the user types those.
() => {
  // first non-empty line, no required marks: "Resume/CV ✱\nATTACH RESUME" -> "Resume/CV"
  const clean = (t) => ((t || "").split("\n").map((s) => s.trim()).find((s) => s) || "")
    .replace(/[✱*]/g, "").replace(/\s+/g, " ").trim();
  const BOX = ".application-question, fieldset, [class*=_fieldEntry], [class*=question], .field";
  const HEADS = [".application-label", "legend", "[class*=_label]", "[class*=label]", "[class*=Label]", "label",
                 "h3", "h4", "p"];
  const questionBox = (e) => e.closest(BOX);          // nearest container, whichever kind it is
  const headOf = (box) => {
    if (!box) return "";
    for (const s of HEADS) { const h = box.querySelector(s); if (h && clean(h.innerText)) return clean(h.innerText); }
    return "";
  };
  const shown = (e) => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return s.display !== "none" && s.visibility !== "hidden" && (r.width > 0 || r.height > 0);
  };
  const visible = (e) => {
    if (e.type === "file") return true;              // file inputs are often visually hidden
    if (shown(e)) return true;
    // styled radios/checkboxes hide the input and show its label or a sibling instead
    if (e.type === "radio" || e.type === "checkbox")
      return shown((e.labels && e.labels[0]) || null) || shown(e.parentElement);
    return false;
  };
  const unique = (sel) => { try { return document.querySelectorAll(sel).length === 1; } catch (_) { return false; } };
  const css = (e) => {
    if (e.id && unique("#" + CSS.escape(e.id))) return "#" + CSS.escape(e.id);
    if (e.name) {
      const s = `${e.tagName.toLowerCase()}[name="${e.name.replace(/"/g, '\\"')}"]`;
      if (unique(s)) return s;
      const same = [...document.querySelectorAll(s)];
      return `${s} >> nth=${same.indexOf(e)}`;          // Playwright: the n-th of several same-named boxes
    }
    return null;
  };
  const ownLabel = (e) => {
    if (e.labels && e.labels.length) {
      const t = clean([...e.labels].map((l) => l.innerText).join(" "));
      if (t) return t;
    }
    const by = e.getAttribute("aria-labelledby");
    if (by) {
      const t = clean(by.split(/\s+/).map((id) => (document.getElementById(id) || {}).innerText || "").join(" "));
      if (t) return t;
    }
    if (e.getAttribute("aria-label")) return clean(e.getAttribute("aria-label"));
    return "";
  };
  // the field's own label, then its placeholder, then the heading of its question container
  // placeholders like "Type your response" say nothing about the question
  const GENERIC = /^(type|enter|start typing|your (answer|response)|select|search|choose|write)\b/i;
  const placeholder = (e) => { const p = clean(e.placeholder || ""); return GENERIC.test(p) ? "" : p; };
  const labelOf = (e) => ownLabel(e) || placeholder(e) || headOf(questionBox(e)) || clean(e.placeholder || e.name || "");
  const requiredOf = (e) => {
    if (e.required || e.getAttribute("aria-required") === "true") return true;
    let raw = ((e.labels && e.labels[0]) || {}).innerText || "";
    const box = questionBox(e);
    const head = box && box.querySelector(".application-label, legend, [class*=_label], label");
    if (head) raw += " " + head.innerText;
    return /[✱*]/.test(raw);
  };
  const skip = /captcha|csrf|token|^origin$|^referer$|^source$|^accountId$|timezone|linkedInData|resumeStorageId|socialReferralKey|socialSource|selectedLocation/i;
  // the question text right before a group of same-named radios, for forms without per-question boxes
  const headingBefore = (e) => {
    let n = (e.closest("label") || e);
    for (let i = 0; i < 4 && n; i++) {
      let p = n.previousElementSibling;
      while (p && p.tagName === "LABEL") p = p.previousElementSibling;
      if (p && clean(p.innerText)) return clean(p.innerText);
      n = n.parentElement;
    }
    return "";
  };

  const out = [], groups = new Map();
  for (const e of document.querySelectorAll("input, select, textarea")) {
    const type = (e.type || e.tagName).toLowerCase();
    if (["hidden", "submit", "button", "reset", "image", "search", "password"].includes(type)) continue;
    if (skip.test(e.name || "") || skip.test(e.id || "")) continue;
    if (!visible(e)) continue;
    if (type === "radio" || type === "checkbox") {
      const name = e.name || e.id;
      const optLabel = clean(((e.labels && e.labels[0]) || {}).innerText || e.value);
      // options sharing a name are one question; options with their own names (Ashby) group by container
      const shared = e.name && document.querySelectorAll(`input[name="${e.name.replace(/"/g, '\\"')}"]`).length > 1;
      const box = questionBox(e);
      const gkey = shared ? type + ":" + name : (box || type + ":" + name);
      const one = e.name ? `input[name="${e.name.replace(/"/g, '\\"')}"]` : css(e);
      if (!groups.has(gkey)) {
        const boxedAlone = box && box.querySelectorAll("input[type=radio], input[type=checkbox]").length ===
          document.querySelectorAll(`input[name="${(e.name || "").replace(/"/g, '\\"')}"]`).length;
        const glabel = (shared && !boxedAlone ? headingBefore(e) : "") || headOf(box) || ownLabel(e);
        groups.set(gkey, {key: name, label: glabel, type: type === "radio" ? "radio" : "checkbox",
                          required: requiredOf(e), options: [], selector: one, _parts: [one]});
        out.push(groups.get(gkey));
      }
      const g = groups.get(gkey);
      g.options.push(optLabel);
      if (!g._parts.includes(one)) { g._parts.push(one); g.selector = g._parts.join(", "); }
      continue;
    }
    const label = labelOf(e);
    if (e.getAttribute("role") === "combobox") {
      out.push({key: e.id || e.name || label, label, type: "combobox", required: requiredOf(e), options: [],
                selector: css(e)});
      continue;
    }
    const rec = {key: e.name || e.id || label, label, required: requiredOf(e), options: [], selector: css(e),
                 type: type === "select-one" ? "select" : type === "select-multiple" ? "multiselect"
                       : type === "textarea" ? "textarea" : type === "file" ? "file" : "text"};
    if (e.tagName === "SELECT") rec.options = [...e.options].map((o) => clean(o.text)).filter((t) => t && !/^select/i.test(t));
    if (rec.selector) out.push(rec);
  }
  // single checkboxes (e.g. "I agree") keep their own label rather than a group heading
  for (const f of out) if (f.type === "checkbox" && f.options.length === 1 && !f.label) f.label = f.options[0];
  // keys must be unique within a form
  const seen = {};
  for (const f of out) {
    delete f._parts;
    if (seen[f.key]) f.key = `${f.key}#${++seen[f.key]}`; else seen[f.key] = 1;
  }
  return out;
}
