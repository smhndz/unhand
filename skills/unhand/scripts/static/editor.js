// Writing editor: document saving, page layout/preview, direct-on-page typing (#pen), tables, equations, and export.
import { $, el, ruler, SAVED, kept, val, PLAIN, S, hooks } from "./state.js";
import { INKS, SHAPES, SETS, ltr, tidy, icon, uiIcon } from "./i18n.js";
import { Bad, base, call, said, trying, remember, ready, newid } from "./api.js";
import {
  PIC, ispic, picof, partof, mates, partname, partly, along, loose,
  picat2, frame2, pick, redraw, dropped, nudge, resized, inshape,
  removeparts, saying, picline, editpic, pickpic, drawopen,
} from "./diagram.js";

// ---- text from a file, and keys for equations
// the pages cannot be used while a file is read or a long text is drawn for the field
export function cover() {
  const t = S.t;
  const x = !$("busy").hidden ? t.extracting : S.slow ? t.preparing : "", C = $("cover");
  C.hidden = !x;
  $("board").inert = $("bar").inert = !!x;
  $("desk").classList.toggle("shut", !!x);
  C.querySelector("b").textContent = x;
  if (x && !C.querySelector(".pen")) C.firstChild.prepend(document.querySelector("#reading .pen").cloneNode(true));
}

export function lock(on, name = "") {
  $("busy").hidden = !on;
  $("busyfile").textContent = name;
  $("words").readOnly = on;
  $("words").inert = on;
  $("tools").inert = on;
  $("eq").inert = on;
  $("field").ariaBusy = on;
  if (on) letgo();
  cover();
  if (on && !$("busy").querySelector(".pen")) $("busy").prepend(document.querySelector("#reading .pen").cloneNode(true));
}

export function attach(f, fresh) {
  const t = S.t;
  const me = ++S.extracting, mine = S.paper, wait = ms => new Promise(q => setTimeout(q, ms));
  let id = 0, got = false, again = false, before = null, put = "";
  const gone = () => me != S.extracting || S.paper != mine;
  lock(true, f.name);
  trying("werr", async () => {
    try {
      const shown = wait(400);
      let r = await call("textfile?file=" + encodeURIComponent(f.name) + (fresh ? "&fresh=1" : ""), 0, f);
      id = r.id;
      while (r.text == null && !gone()) {
        await wait(400);
        r = await call("document", { id });
        if (r.text == null && !r.agent) throw new Bad(t.e_noagent);
      }
      await shown;
      if (gone()) { if (id) call("document", { id, stop: true }).catch(() => {}); return; }
      if (!tidy(r.text).trim()) throw new Bad(t.e_empty);
      got = true;
      again = r.again;
      const v = $("words").value, own = (fresh && v.endsWith(fresh) ? v.slice(0, -fresh.length) : v).trimEnd();
      put = tidy(r.text);  // read again: only the text of the file is replaced
      before = fresh ? null : own;
      $("words").value = (own ? own + "\n\n" : "") + put;
      S.stale = true;
      mainstep();
      saveSoon();
      if (r.left) { $("werr").className = "soft"; $("werr").textContent = t.leftout; }
    } catch (x) {
      if (!gone()) throw x;
    } finally {
      if (me == S.extracting) lock(false);
    }
  }, $("preview"), $("pdf")).then(async () => {
    $("pdf").disabled = $("photo").disabled = !S.doc;
    if (!got || gone() || S.view != "write") return;
    const said = $("werr").textContent;
    if (await preview() && said && !$("werr").textContent) { $("werr").className = "soft"; $("werr").textContent = said; }
    if (before && !gone()) {
      const all = $("words").value, rest = all.slice(before.length + 2);
      $("werr").className = "soft";
      $("werr").append((said ? " " : "") + S.t.added + " ", el("button", { type: "button", className: "link", textContent: S.t.onlyfile, onclick: () => { if ($("words").value != all) return; $("words").value = rest; live(); $("werr").textContent = ""; } }));
    }
    if (again && !gone()) {
      $("werr").className = "soft";
      $("werr").append(" " + S.t.readbefore + " ", el("button", { type: "button", className: "link", textContent: S.t.readagain, onclick: () => attach(f, put) }));
    }
  });
}

function insert(a, b = "", sign = false) {
  const w = $("words"), i = w.selectionStart, j = w.selectionEnd, v = w.value;
  const line = v.slice(v.lastIndexOf("\n", i - 1) + 1, i), inside = (line.match(/\$/g) || []).length % 2;
  if (!inside && !sign) { a = "\u2066$" + a; b += "$\u2069"; }
  w.setRangeText(a + v.slice(i, j) + b, i, j, "end");
  const at = i + a.length + (j - i);
  w.focus();
  w.setSelectionRange(at, at);
  live();
}

export function eqkeys() {
  const t = S.t;
  $("shapes").replaceChildren(...Object.keys(SHAPES).map(k => el("button", { type: "button", textContent: t[k], onclick: () => insert(...SHAPES[k]) })));
  $("keys").replaceChildren(...[..."+-×÷=≠<>≤≥±≈∞→∈∪∩⊂∅∀∃∂∇°αβγδεθλμπρσφωΔΣΩ"].map(c => el("button", { type: "button", textContent: c, onclick: () => insert(c, "", true) })));
}

let fitOverride = null;
let fitBusy = false;

const DEFAULT_PEN_COLORS = { heading: "#a81c24", question: "#1c1c20", equation: "#14613a" };

export function getPenColors() {
  const raw = (kept.pen_colors && typeof kept.pen_colors == "object") ? kept.pen_colors : {};
  const fromRules = (kept.pen_rules && typeof kept.pen_rules == "object") ? kept.pen_rules : {};
  const pickColor = (k) => {
    const c = raw[k] || (fromRules[k] && fromRules[k].color) || "";
    return /^#[0-9a-fA-F]{6}$/.test(c) ? c : DEFAULT_PEN_COLORS[k];
  };
  return {
    heading: pickColor("heading"),
    question: pickColor("question"),
    equation: pickColor("equation"),
  };
}

export function penRulesPayload() {
  if (!kept.pen_rules) return false;
  const pc = getPenColors();
  return {
    heading: { color: pc.heading, scale: 1.18 },
    question: { color: pc.question, scale: 1.0 },
    equation: { color: pc.equation, scale: 1.0 },
  };
}

function setFitStatus(msg = "", kind = "") {
  const box = $("fitstatus");
  if (!box) return;
  box.textContent = msg || "";
  box.className = "fit-status" + (kind ? " " + kind : "");
  box.hidden = !msg;
}

export function syncPageCountUI() {
  const real = S.doc && S.doc.real ? S.doc.real : 1;
  if ($("fitpages") && !fitBusy && document.activeElement != $("fitpages")) {
    $("fitpages").value = String(real);
  }
  const curVal = parseInt($("fitpages") && $("fitpages").value, 10) || real;
  if ($("fitminus")) $("fitminus").disabled = fitBusy || curVal <= 1;
  if ($("fitplus")) $("fitplus").disabled = fitBusy || curVal >= 100;
  $("fitpages").disabled = fitBusy;
  if ($("fitauto")) $("fitauto").hidden = !fitOverride;
}

function syncPenColorsUI() {
  const on = !!kept.pen_rules;
  if ($("penrules")) $("penrules").checked = on;
  if ($("penrules-colors")) $("penrules-colors").hidden = !on;
  const pc = getPenColors();
  if ($("pc-heading")) $("pc-heading").value = pc.heading;
  if ($("pc-question")) $("pc-question").value = pc.question;
  if ($("pc-equation")) $("pc-equation").value = pc.equation;
}

// ---- choices that are always in sight
export function sets() {
  const t = S.t;
  const curPaper = val("paper");
  const isTpl = String(curPaper).startsWith("template:");
  const tpls = S.templates || [];
  const picked = (x, v) => { if (x == "paper" || x == "page" || x == "big") { fitOverride = null; setFitStatus(""); } kept[x] = v; remember({ sets: kept }); S.stale = true; sets(); mainstep(); if ($("words").value.trim()) preview(); else draw(); };
  $("sets").replaceChildren(...Object.entries(SETS).map(([x, o]) => {
    const items = Array.isArray(o) ? o.map(v => [v, v]) : Object.entries(o);
    if (x == "paper") {
      for (const tpl of tpls) items.push([tpl.name, "template:" + tpl.id]);
    }
    const disabled = isTpl && (x == "page" || x == "big");
    if (x != "paper") {
      const pick = el("select", { id: x, disabled, onchange: e => { picked(x, e.target.value); $(x).focus(); } }, ...items.map(([a, v]) => el("option", { value: v, textContent: t[a] || a })));
      pick.value = val(x);
      return el("label", { className: "pick2" }, el("span", { textContent: t[x] }), pick);
    }
    const fs = el("fieldset", { className: "seg" + (disabled ? " tpl-disabled" : ""), id: x, disabled },
      el("legend", { textContent: t[x] }),
      el("div", {}, ...items.map(([a, v]) =>
        el("label", {}, el("input", {
          type: "radio", name: x, value: v, checked: val(x) == v,
          onchange: () => picked(x, v)
        }), t[a] || a)
      ))
    );
    if (x == "paper") {
      const actions = el("div", { className: "row tpl-actions" },
        el("button", { type: "button", className: "link", textContent: t.tpl_add, onclick: () => hooks.openTemplateModal(null) })
      );
      if (isTpl) {
        actions.append(el("button", { type: "button", className: "link", textContent: t.tpl_edit, onclick: () => hooks.openTemplateModal(curPaper.slice(9)) }));
      }
      fs.append(actions);
    }
    return fs;
  }));
  if ($("diacritics")) $("diacritics").checked = !!kept.diacritics;
  if ($("fatigue")) $("fatigue").checked = !!kept.fatigue;
  extras();
  syncPenColorsUI();
  syncPageCountUI();
  if ($("pdfquality")) $("pdfquality").value = kept.quality || "print";
}

// what only some texts need is there when the text has it
const MARKS = /\*\*[^\s*]|^```|\\[([]|^[•▪●○◦–—] |[\u{1F300}-\u{1FAFF}]/mu;
function extras() {
  const v = $("words").value;
  $("diacbox").hidden = !kept.diacritics && !/[\u064b-\u0652]/.test(v);
  $("cleanrow").hidden = !MARKS.test(v);
}

export function whose() {
  $("who").replaceChildren(...S.state.hands.filter(h => h.ready || h.name == S.hand).map(h => el("option", { value: h.name, textContent: hooks.title(h.name) })));
  $("who").value = S.hand;
  const own = hooks.title(S.hand) == S.hand;
  $("mineonly").hidden = !own;
  $("readynote").hidden = own;
}

// ---- tables: typed in a grid, kept in the text as | a | b | rows
let grid = [], spot = null, tablespot = null, activeCell = [0, 0];
export const ROW = /^[\s\u2066\u2069]*\|.*\|[\s\u2066\u2069]*$/;
export const RULE = /^[\s|:-]*-[\s|:-]*$/;

const cellsof = l => {
  const held = [];
  return l.trim()
    .replace(/\$[^$]+\$/g, m => "\ue000" + (held.push(m) - 1) + "\ue001")
    .replace(/^[\u2066\u2069]*\||\|[\u2066\u2069]*$/g, "")
    .split(/(?<!\\)\|/)
    .map(c => c.replace(/\ue000(\d+)\ue001/g, (_, i) => held[i]).replace(/[\u2066\u2069]/g, "").replace(/\\\|/g, "|").trim());
};

function tableat(at) {
  const ls = at.text.split("\n");
  let n = at.text.slice(0, at.i).split("\n").length - 1;
  if (!ROW.test(ls[n])) return null;
  let a = n, b = n;
  while (a > 0 && ROW.test(ls[a - 1])) a--;
  while (b < ls.length - 1 && ROW.test(ls[b + 1])) b++;
  return b > a ? { a, b, rows: ls.slice(a, b + 1).filter(l => !RULE.test(l)).map(cellsof) } : null;
}

function syncMergeButtons() {
  const [r, c] = activeCell;
  const rows = grid.length, cols = rows ? grid[0].length : 0;
  if ($("mergeright")) $("mergeright").disabled = !(r >= 0 && r < rows && c >= 0 && c + 1 < cols);
  if ($("mergedown")) $("mergedown").disabled = !(r >= 0 && r + 1 < rows && c >= 0 && c < cols);
  if ($("unmerge")) {
    const cur = (grid[r] && grid[r][c] || "").trim();
    const right = (grid[r] && grid[r][c + 1] || "").trim();
    const down = (grid[r + 1] && grid[r + 1][c] || "").trim();
    $("unmerge").disabled = !(cur == "[<]" || cur == "[^]" || right == "[<]" || down == "[^]");
  }
}

function showcells(r = 0, c = 0) {
  r = Math.max(0, Math.min(r, grid.length - 1));
  c = Math.max(0, Math.min(c, (grid[0] ? grid[0].length : 1) - 1));
  activeCell = [r, c];
  $("cells").dir = /[\u0621-\u064a]/.test(grid.flat().join("")) || S.L == "ar" && !grid.flat().join("") ? "rtl" : "ltr";
  $("cells").replaceChildren(el("table", {}, ...grid.map((row, i) => el("tr", {}, ...row.map((v, j) =>
    el("td", {}, el("input", {
      ...(v == "[<]" || v == "[^]" ? { value: "", readOnly: true, className: "joined", placeholder: S.t.merged } : { value: v }), dir: "auto", ariaLabel: (i + 1) + ", " + (j + 1),
      onfocus: () => { activeCell = [i, j]; syncMergeButtons(); },
      oninput: e => { grid[i][j] = e.target.value; syncMergeButtons(); },
      onkeydown: e => {
        if (e.key != "Enter") return;
        e.preventDefault();
        if (i == grid.length - 1) { grid.push(row.map(() => "")); showcells(i + 1, 0); }
        else $("cells").querySelectorAll("tr")[i + 1].querySelectorAll("input")[j].focus();
      }
    }))
  )))));
  $("rowless").disabled = grid.length < 2;
  $("colless").disabled = grid[0].length < 2;
  syncMergeButtons();
  const f = $("cells").querySelectorAll("tr")[r];
  if (f) f.querySelectorAll("input")[c].focus();
}

export function opentable(at) {
  const t = S.t;
  tablespot = at;
  spot = tableat(at);
  grid = spot ? spot.rows : Array.from({ length: 3 }, () => ["", "", ""]);
  const m = Math.max(...grid.map(r => r.length));
  grid = grid.map(r => [...r, ...Array(m - r.length).fill("")]);
  $("tabletitle").textContent = spot ? t.tableedit : t.tablenew;
  $("tableok").textContent = spot ? t.tablesave : t.tableput;
  $("tabled").showModal();
  showcells();
}

export function edittable(w) {
  const r = S.doc.rows.find(r => (r.key + "").startsWith("t" + w.table + "."));
  if (r && $("words").value == S.doc.text) opentable({ text: S.doc.text, i: r.lo });
}

// ---- documents: every one is saved by itself while the user works
export const plainchanges = () => Object.fromEntries([...S.changes].map(([i, c]) => [i, [c.dx, c.dy, c.c, c.p, c.t || 0, c.d || 0]]));

export function mywork() {
  const text = $("words").value;
  return !S.paper || !text.trim() ? "" : JSON.stringify({
    doc: S.paper, text, hand: S.paperhand, ink: S.ink,
    sets: {
      ...Object.fromEntries(Object.keys(SETS).map(k => [k, val(k)])),
      diacritics: !!kept.diacritics,
      fatigue: !!kept.fatigue,
      pen_rules: penRulesPayload(),
      pen_colors: getPenColors(),
      fit: fitOverride,
    },
    number: S.doc ? S.doc.number : 0, changes: plainchanges()
  });
}

export function saveSoon() {
  clearTimeout(S.savetimer);
  S.savetimer = setTimeout(saveNow, 700);
}

export async function saveNow() {
  clearTimeout(S.savetimer);
  if (S.drawing) await S.drawing;
  const w = mywork();
  if (!w || w == S.savedas || S.writes) return;
  S.savedas = w;
  try { await call("work", 0, w); } catch { S.savedas = ""; }
}

function blank() {
  closeCrossPopover(false);
  letgo();
  fitOverride = null;
  setFitStatus("");
  S.doc = null;
  S.changes = new Map();
  S.past = [];
  S.ahead = [];
  S.sel.clear();
  S.aim = false;
  S.stale = true;
  $("werr").textContent = "";
  syncPageCountUI();
}

// fresh: an empty document. Otherwise the user comes back to the one they were writing
export function writing(name, fresh) {
  const w = $("words");
  if (fresh || !S.paper || S.paperhand != name) {
    blank();
    S.paper = newid();
    S.savedas = "";
    w.value = "";
  }
  S.hand = S.paperhand = name;
  S.stale = true;
  whose();
  $("werr").textContent = "";
  hooks.go("write");
  inks();
  draw();
  standing();
  const mine = S.paper;
  call("warm", { name }).then(r => {
    if (!w.value && !S.doc && S.paper == mine && r.draft) { w.value = tidy(r.draft); live(); }
    hooks.tick();
  }, () => {});
}

export async function opendoc(p) {
  blank();
  S.paper = p.id;
  S.savedas = "";
  S.hand = S.paperhand = p.hand;
  if (S.windows) S.windows.postMessage({ paper: S.paper, me: S.me });
  $("words").value = "";
  $("standing").hidden = true;
  whose();
  hooks.go("write");
  inks();
  S.writes = true;
  bar();
  waiting();
  hooks.tick();
  $("panel").inert = true;
  await trying("werr", async () => {
    const r = await call("paper_open", { doc: p.id });
    S.hand = S.paperhand = r.hand;
    $("words").value = r.text;
    if (r.ink) S.ink = r.ink;
    Object.assign(kept, { diacritics: false, fatigue: false, pen_rules: false }, r.sets || {});
    fitOverride = kept.fit || null;
    delete kept.fit;
    if (r.doc) {
      S.doc = apart(Object.assign(r.doc, { blanks: r.blanks, name: S.hand, text: r.laid }));
      S.changes = new Map(Object.entries(r.changes).map(([i, [dx, dy, c, p, t = 0, d = 0]]) => [i, { dx, dy, c, p, t, d }]));
      S.stale = r.text != r.laid;
    }
  });
  $("panel").inert = false;
  S.writes = false;
  if (!$("words").value) S.paper = newid();
  S.savedas = mywork();
  whose();
  sets();
  inks();
  draw();
  standing();
  hooks.tick();
  if (S.view == "write" && $("words").value.trim() && (!S.doc || S.stale)) live();
}

export function docs() {
  const t = S.t;
  const D = $("docs"), ps = S.state.papers || [];
  D.hidden = !ps.length;
  D.replaceChildren(
    el("h2", { textContent: t.docs, style: "margin-bottom:16px" }),
    el("div", {}, ...ps.map(p => {
      const name = p.title || t.untitled, open = () => opendoc(p);
      const look = el("button", { type: "button", className: "look sheetlook", ariaLabel: name, onclick: open });
      if (p.seen) look.style.backgroundImage = `url("${base}/thumb?doc=${p.id}&v=${p.at}")`;
      else look.append(el("span", { className: "soft", textContent: t.unseen }));
      const day = new Date(p.at * 1000).toLocaleString(S.L == "ar" ? "ar-IQ-u-nu-latn" : "en", { day: "numeric", month: "long", hour: "numeric", minute: "2-digit" });
      return el("div", { className: "hand" }, look, el("div", { className: "foot" },
        el("div", { className: "hand-head" }, el("h2", { textContent: name, dir: "auto" })),
        el("div", { className: "soft", textContent: hooks.title(p.hand) + (S.L == "ar" ? "، " : ", ") + day }),
        el("div", { className: "hand-actions" },
          el("button", { type: "button", className: "b main hand-primary", onclick: open },
            uiIcon("write"),
            el("span", { textContent: t.open })
          ),
          el("button", {
            type: "button", className: "act-btn danger", ariaLabel: t.deldoc + " " + name, onclick: async () => {
              if (!confirm(S.t.dropask(name))) return;
              if (S.paper == p.id) { S.paper = ""; $("words").value = ""; }
              await call("paper_drop", { doc: p.id });
              hooks.start();
            }
          }, uiIcon("trash"), el("span", { textContent: t.deldoc }))
        )
      ));
    }))
  );
}

function dots(now, set) {
  const t = S.t;
  const own = el("input", { type: "color", value: now && /^#\w{6}$/.test(now) ? now : "#000000", ariaLabel: t.other, title: t.other });
  own.onchange = () => set(own.value);
  return [...Object.entries(INKS).map(([a, c]) => {
    const b = el("button", { type: "button", className: "dot", ariaLabel: t[a], title: t[a], onclick: () => set(c) });
    b.style.background = c;
    b.setAttribute("aria-pressed", c == now);
    return b;
  }), own];
}

export function inks() {
  document.documentElement.style.setProperty("--pen", S.ink);
  $("ink").replaceChildren(...dots(S.ink, c => { S.ink = c; inks(); saveSoon(); }));
}

// the pen cannot stand in the rows of a drawing
const apart = d => { d.held = d.rows.filter(r => r.held); d.rows = d.rows.filter(r => !r.held); return d; };
export const get = i => S.changes.get(i) || { dx: 0, dy: 0, c: null, p: 0, t: 0, d: 0 };
export const chosen = () => !S.doc ? [] : S.sel.size ? S.doc.words.filter(w => S.sel.has(w.id)) : S.pen ? under() : [];
const isbox = w => Boolean(w && w.id && w.id[0] == "b");
const line = w => S.doc.words.filter(x => x.row == w.row && !isbox(x));
const tableof = w => w.table == null ? [w] : S.doc.words.filter(x => x.table == w.table);

export function select(ws, add) {
  closeCrossPopover(false);
  if (!add) S.sel.clear();
  ws.forEach(w => S.sel.add(w.id));
  if (!S.sel.size) $("grip").hidden = true;
  bar();
  place();
}

// what Ctrl+Z goes back to. at: where the pen was
export function snap(at) {
  S.ahead = [];
  S.past.push({ text: S.doc.text, sizes: { ...S.doc.sizes }, changes: new Map([...S.changes].map(([a, b]) => [a, { ...b }])), at });
  if (S.past.length > 200) S.past.shift();
}

export function keep() {
  S.ahead = [];
  S.past.push(new Map([...S.changes].map(([a, b]) => [a, { ...b }])));
  if (S.past.length > 100) S.past.shift();
}

export function change(ws, fn) {
  ws.forEach(w => S.changes.set(w.id, fn({ ...get(w.id) })));
  place();
  dress();
}

// an empty page before anything is written
export function plain() {
  const mm = 300 / 25.4;
  const p = val("paper");
  if (String(p).startsWith("template:") && hooks.getTemplate) {
    const tpl = hooks.getTemplate(p);
    if (tpl) {
      return {
        W: Math.floor(tpl.page_mm[0] * mm),
        H: Math.floor(tpl.page_mm[1] * mm),
        top: Math.max(tpl.first_line_mm, tpl.margins_mm.top) * mm,
        bottom: tpl.margins_mm.bottom * mm,
        gap: tpl.line_spacing_mm * mm,
        paper: p,
        pages: 1,
      };
    }
  }
  const [w, h] = { a4: [210, 297], a5: [148, 210], a3: [297, 420], letter: [215.9, 279.4] }[val("page")];
  return { W: Math.floor(w * mm), H: Math.floor(h * mm), top: 25 * mm, bottom: 18 * mm, gap: val("big") * (p == "grid" ? .55 : 1) * mm, paper: p, pages: 1 };
}

function sheet(D) {
  const d = el("div", { className: "page" });
  d.style.aspectRatio = D.W + "/" + D.H;
  if (D.paper && String(D.paper).startsWith("template:")) {
    d.classList.add("custom-tpl");
    const url = hooks.templateBgUrl ? hooks.templateBgUrl(String(D.paper).slice(9)) : `${base}/template-bg?id=${encodeURIComponent(String(D.paper).slice(9))}`;
    d.style.backgroundImage = `url("${url}")`;
    d.style.backgroundSize = "100% 100%";
    return d;
  }
  let s = "";
  if (D.paper != "white") for (let y = D.top; y <= D.H - D.bottom + 1; y += D.gap) s += `<path d="M0 ${y + 1}H${D.W}" stroke="#b2c8e0" stroke-width="2"/>`;
  if (D.paper == "grid") for (let x = D.gap / 2; x < D.W; x += D.gap) s += `<path d="M${x + 1} 0V${D.H}" stroke="#cddbea" stroke-width="2"/>`;
  d.innerHTML = `<svg viewBox="0 0 ${D.W} ${D.H}" aria-hidden="true">${s}</svg>`;
  return d;
}

// pages and words that are there already stay, so that nothing flickers while the user writes
export function draw() {
  const t = S.t;
  const P = $("pages"), D = S.doc || plain();
  const bgKey = D.paper && String(D.paper).startsWith("template:") && hooks.templateBgUrl ? hooks.templateBgUrl(String(D.paper).slice(9)) : "";
  const key = [D.W, D.H, D.top, D.bottom, D.gap, D.paper, bgKey] + "", empty = !S.doc || !S.doc.words.length;
  $("pdf").disabled = $("photo").disabled = empty;
  if (P.dataset.sheet != key) P.replaceChildren();
  P.dataset.sheet = key;
  [...P.children].forEach(e => { if (!e.classList.contains("page")) e.remove(); });
  while (P.children.length > D.pages) P.lastChild.remove();
  while (P.children.length < D.pages) P.append(sheet(D));
  const liveSet = new Set(S.doc ? S.doc.words.map(w => w.el) : []);
  P.querySelectorAll(".word,.blank,.example").forEach(e => { if (!liveSet.has(e)) e.remove(); });
  if (!S.doc || empty && !S.pen && !$("words").value.trim()) {
    const e = el("p", { className: "blank", textContent: t.blank, dir: "auto" });
    e.dataset.t = "blank";
    P.firstChild.append(e);
    if (!$("words").value.trim()) P.firstChild.append(el("button", { type: "button", className: "b example", textContent: t.example, onclick: example }));
  }
  if (S.doc) for (const w of S.doc.words) if (!w.el) piece(w);
  syncPageCountUI();
  bar();
  place();
  dress();
  caret();
}

// the pictures of words in another thickness or darkness come from the program
export async function dress(d = S.doc, ch = S.changes) {
  if (!d || d == S.doc && S.drawing) return;
  const need = {}, of = {};
  for (const w of d.words) {
    const c = ch.get(w.id) || {}, k = (c.t || 0) + "/" + (c.d || 0);
    if (w.face && w.face.k == k && w.face.of == w.img) continue;
    if (k == "0/0") w.face = { k, of: w.img, img: w.img, pad: 0 };
    else { need[w.id] = [c.t || 0, c.d || 0]; of[w.id] = w.img; }
  }
  if (d != S.doc || Object.keys(need).length) {
    if (d == S.doc && S.dressing) return S.dressing;
    if (Object.keys(need).length) {
      const job = call("weigh", { number: d.number, words: need }), shown = d == S.doc;
      if (shown) S.dressing = job;
      try {
        const r = await job;
        await Promise.all(Object.values(r).map(x => ready(x.img)));
        for (const w of d.words) if (r[w.id]) w.face = { k: need[w.id].join("/"), of: of[w.id], ...r[w.id] };
      } catch {
        if (!shown || d == S.doc) return;
      } finally {
        if (S.dressing == job) S.dressing = null;
      }
      if (shown && S.doc) { place(true); caret(); dress(); }
    }
  } else place(true);
}

const PAGEGAP = 28;
export const zoom = () => S.doc.W / $("pages").querySelector(".page").clientWidth;

// a word dropped below or above its page goes to the next one
function rehome(ws) {
  const step = S.doc.H + PAGEGAP * zoom();
  ws.forEach(w => {
    const c = { ...get(w.id) };
    for (;;) {
      const y = w.y + c.dy + w.h / 2, at = w.page + c.p;
      if (y > S.doc.H + PAGEGAP * zoom() / 2 && at < S.doc.real - 1) { c.p++; c.dy -= step; }
      else if (y < -PAGEGAP * zoom() / 2 && at > 0) { c.p--; c.dy += step; }
      else break;
    }
    S.changes.set(w.id, c);
  });
  place();
  caret();
}

function align(how) {
  const rows = new Map(), some = partly();
  chosen().forEach(w => { const k = (w.table == null ? w.row : "t" + w.table) + "/" + get(w.id).p; rows.set(k, [...(rows.get(k) || []), w]); });
  if (!rows.size) return;
  some.size ? snap(null) : keep();
  const was = new Map([...some].map(i => [i, get(i)]));
  for (const ws of rows.values()) {
    const ml = S.doc.margin_left ?? S.doc.margin, mr = S.doc.margin_right ?? S.doc.margin;
    const a = Math.min(...ws.map(w => w.x + get(w.id).dx)), b = Math.max(...ws.map(w => w.x + w.w + get(w.id).dx));
    const d = how == "acenter" ? (S.doc.W - a - b) / 2 : how == "aright" ? S.doc.W - mr - b : ml - a;
    ws.forEach(w => S.changes.set(w.id, { ...get(w.id), dx: get(w.id).dx + d }));
  }
  place();
  bar();
  caret();
  if (some.size) dropped(was);
}

function putAt(v) {
  const page = v.target.closest(".page");
  if (!page) return;
  const z = zoom(), R = page.getBoundingClientRect(), n = [...$("pages").querySelectorAll(".page")].indexOf(page);
  const ws = chosen(), step = S.doc.H + PAGEGAP * z, Y = w => w.y + get(w.id).dy + (w.page + get(w.id).p) * step;
  const xs = ws.flatMap(w => [w.x + get(w.id).dx, w.x + get(w.id).dx + w.w]), ys = ws.flatMap(w => [Y(w), Y(w) + w.h]);
  const dx = (v.clientX - R.left) * z - (Math.min(...xs) + Math.max(...xs)) / 2;
  const dy = (v.clientY - R.top) * z + n * step - (Math.min(...ys) + Math.max(...ys)) / 2;
  const some = partly(ws);
  some.size ? snap(null) : keep();
  const all = along(ws, some), was = new Map(all.map(w => [w.id, get(w.id)]));
  all.forEach(w => { const c = get(w.id); S.changes.set(w.id, { ...c, dx: c.dx + dx, dy: c.dy + dy }); });
  S.aim = false;
  rehome(ws.filter(w => !some.has(w.id)));
  bar();
  if (some.size) dropped(was);
}

function piece(w) {
  if (isbox(w)) {
    const e = el("div", { className: "word box", "aria-hidden": "true" }, el("i"));
    own(e, w);
    return e;
  }
  const e = el("div", { className: "word" + (ispic(w) ? " sketch" : ""), tabIndex: 0, role: "button" }, el("i"));
  own(e, w);
  e.onpointerdown = v => grab(e, v);
  e.ondblclick = () => {
    const w = e.w;
    if (S.writes || S.multi || ispic(w)) return;
    if (w.table != null && !w.text) return edittable(w);
    select(line(w));
    caret();
  };
  e.onfocus = () => { if (!S.sel.has(e.w.id) && e.matches(":focus-visible")) { select([e.w]); caret(); } };
  e.onkeydown = v => {
    const a = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[v.key];
    if (!a) return;
    v.preventDefault();
    const s = v.shiftKey ? 30 : 6;
    nudge(a[0] * s, a[1] * s, v.repeat);
    if (!v.repeat) bar();
    caret();
  };
  return e;
}

function grab(e, v, whole) {
  if (v.button) return;
  const w = e.w, add = v.ctrlKey || v.metaKey || v.shiftKey || S.multi, had = S.sel.has(w.id), mine = [w];
  v.preventDefault();
  if (ispic(w) && S.pen) letgo();
  if (document.activeElement == $("say")) $("say").blur();
  if (add || !S.pen) e.focus({ preventScroll: true });
  if (add && had) { mine.forEach(q => S.sel.delete(q.id)); bar(); return place(); }
  if (add || !had) select(mine, add);
  e.setPointerCapture(v.pointerId);
  const z = zoom(), x0 = v.clientX, y0 = v.clientY, some = partly(), ws = along(chosen(), some), was = ws.map(q => get(q.id));
  const left = Math.min(0, -Math.min(...ws.map((q, i) => q.x + was[i].dx))), right = Math.max(0, S.doc.W - Math.max(...ws.map((q, i) => q.x + was[i].dx + q.w)));
  let moved = false;
  e.onpointermove = m => {
    const x = Math.min(right, Math.max(left, (m.clientX - x0) * z)), y = (m.clientY - y0) * z;
    if (!moved) {
      if (Math.hypot(m.clientX - x0, m.clientY - y0) < 4) return;
      moved = true;
      some.size ? snap(null) : keep();
      $("pages").classList.add("free");
      loose(some, true);
      caret();
    }
    ws.forEach((q, i) => S.changes.set(q.id, { ...was[i], dx: was[i].dx + x, dy: was[i].dy + y }));
    place(true);
  };
  e.onpointerup = e.onpointercancel = u => {
    e.onpointermove = e.onpointerup = e.onpointercancel = null;
    $("pages").classList.remove("free");
    if (moved) {
      loose(some, false);
      rehome(ws.filter(q => !some.has(q.id)));
      bar();
      caret();
      if (some.size) dropped(new Map(ws.map((q, i) => [q.id, was[i]])));
      return;
    }
    if (add || whole || u.type != "pointerup") return caret();
    if (had) select(mine);
    shown2(w);
    if (!w.spans.length || S.doc.words.indexOf(w) < 0 || S.writes) { S.quietly = 0; return caret(); }
    // the pen goes to the letter that was clicked
    const page = e.closest(".page").getBoundingClientRect();
    S.spare = null;
    $("pen").inputMode = v.pointerType == "touch" && !had ? "none" : "text";
    hold(follow(inword(w, (x0 - page.left) * z), S.doc.text, $("words").value));
  };
}

function shown2(w) {
  requestAnimationFrame(() => {
    if (!w.el || $("bar").hidden) return;
    const q = w.el.getBoundingClientRect();
    const d = innerWidth > 860 ? Math.min(0, q.top - $("bar").getBoundingClientRect().bottom - 12) : Math.max(0, q.bottom + barlow() + 16 - innerHeight);
    if (d) scrollBy({ top: d, behavior: innerWidth > 860 ? "auto" : "smooth" });
  });
}

function own(e, w) {
  e.w = w;
  w.el = e;
  e.dataset.id = w.id;
  e.ariaLabel = w.text || (ispic(w) ? partname(w) : S.t.wholetable);
}

function mark() {
  const some = partly();
  for (const w of S.doc.words) {
    w.el.classList.toggle("on", S.sel.has(w.id));
    w.el.classList.toggle("all", ispic(w) && S.sel.has(w.id) && !some.has(w.id));
  }
}

export function place(still) {
  if (!S.doc || !S.doc.words[0] || !S.doc.words[0].el) return;
  const pages = $("pages").querySelectorAll(".page");
  if (!pages.length) return;
  for (const w of S.doc.words) {
    const c = get(w.id), s = w.el.style, home = pages[Math.min(S.doc.pages - 1, Math.max(0, w.page + c.p))];
    if (!still && home && w.el.parentNode != home) home.append(w.el);
    const f = w.face || { img: w.img, pad: 0 }, k = f.pad, i = w.el.firstChild.style;
    if (w.el.src != f.img) { w.el.src = f.img; s.setProperty("--m", `url("${f.img}")`); }
    s.left = (w.x + c.dx - k) / S.doc.W * 100 + "%";
    s.top = (w.y + c.dy - k) / S.doc.H * 100 + "%";
    s.width = (w.w + 2 * k) / S.doc.W * 100 + "%";
    s.height = (w.h + 2 * k) / S.doc.H * 100 + "%";
    i.background = c.c || w.color || "";
    i.filter = c.d > 0 ? `brightness(${1 - .1 * c.d})` : "";
  }
  mark();
  if (!still) saveSoon();
}

// one main button: first the preview, then the PDF
function mainstep() {
  saveSoon();
  const fresh = S.doc && !S.stale;
  $("preview").textContent = S.doc ? S.t.update : S.t.preview;
  $("preview").className = fresh ? "b" : "b main";
  // the page follows the text by itself; the button is only for when it could not
  clearTimeout(mainstep.t);
  if (fresh) $("preview").hidden = true;
  else mainstep.t = setTimeout(() => { $("preview").hidden = !S.stale && !!S.doc || !!(S.drawing || S.previewing) || !$("words").value.trim(); }, 1500);
  $("pdf").className = fresh ? "b main" : "b";
}

export function bar() {
  const t = S.t;
  const B = $("bar");
  const b = (x, fn, off, on) => {
    const e = el("button", { type: "button", className: "b", textContent: t[x], onclick: fn, disabled: !!off });
    if (on != null) e.setAttribute("aria-pressed", on);
    return e;
  };
  const group = (...k) => el("div", { className: "group", role: "group" }, ...k);
  B.hidden = S.writes || !S.doc || !S.sel.size && !S.aim && !S.multi;
  $("undo").disabled = !S.past.length || S.writes;
  $("redo").disabled = !S.ahead.length || S.writes;
  $("again").disabled = !S.doc || S.writes;
  $("pages").classList.toggle("aim", S.aim);
  $("pages").classList.toggle("many", S.multi);
  mainstep();
  if (!S.doc) return;
  const p = chosen(), none = !p.length, n = p.filter(w => w.text).length, pics = p.filter(ispic).length;
  const ids = [...new Set(p.filter(ispic).map(picof))], some = partly(p), solo = ids.length == 1 && pics == p.length ? ids[0] : null;
  if (S.aim) return B.replaceChildren(el("b", { textContent: t.aim }), b("cancel", () => { S.aim = false; bar(); caret(); }));
  if (S.multi && none) return B.replaceChildren(el("b", { textContent: t.manyhelp }), b("cancel", () => { S.multi = false; bar(); }));
  const tint = () => el("div", { className: "colors" }, ...dots(none && !S.pen ? null : (none ? S.style.c : get(p[0].id).c) || S.ink, c => restyle(o => ({ ...o, c }))));
  const now = none ? S.style : get(p[0].id), off = none && !S.pen;
  // two buttons with the name of what they change between them
  const pair = (name, less, lessfn, lessoff, more, morefn, moreoff) => {
    const one = (x, sign, fn, no) => el("button", { type: "button", textContent: sign, title: t[x], ariaLabel: t[x], onclick: fn, disabled: !!no });
    return el("div", { className: "pair", role: "group" }, one(less, "−", lessfn, lessoff), el("span", { textContent: t[name] }), one(more, "+", morefn, moreoff));
  };
  const weights = () => [pair("st_thick", "thin", () => weight("t", -1), off || now.t <= -3, "thick", () => weight("t", 1), off || now.t >= 3), pair("st_dark", "pale", () => weight("d", -1), off || now.d <= -3, "deep", () => weight("d", 1), off || now.d >= 3)];
  const other = () => b("reshape", () => trying("werr", async () => {
    if (S.drawing) await S.drawing;
    const seen = new Set();
    for (const w of p.filter(w => w.text && S.doc.words.includes(w))) {
      if (seen.has(w.id)) continue;
      for (const one of (await call("again", { number: S.doc.number, id: w.id })).words) { // a long word goes over several rows
        const x = S.doc.words.find(q => q.id == one.id);
        seen.add(x.id);
        Object.assign(x, one).face = null;
      }
    }
    place();
    dress();
    caret();
    for (const i of ids) {
      const mine = new Set(p.filter(w => picof(w) == i).map(partof));
      snap(null);
      await redraw(i, items => {
        for (const x of items) if (mine.has(x.u + "") || mine.has(x.u + "t") || x.g != null && mine.has("g" + x.g)) x.r = (x.r || 0) + 1;
      });
    }
  }), !n && !pics);
  const sized = () => [pair("st_size", "smaller", () => grow(1 / 1.15), none, "bigger", () => grow(1.15), none)];
  const inside = solo ? () => editpic(solo) : p.length && p[0].table != null && p.every(w => w.table == p[0].table) ? () => edittable(p[0]) : null;
  const change2 = () => b(solo ? "editpic" : "editit", inside, !inside);
  const entire = () => b("wholepic", () => { select(ids.flatMap(mates)); caret(); }, !some.size);
  saying(p);
  $("floatkit").replaceChildren(tint(), el("div", { className: "group" }, ...sized(), ...weights()));
  if (!S.sel.size) return;
  const sides = el("div", { className: "pick", role: "group" }, ...(S.L == "ar" ? ["aright", "acenter", "aleft"] : ["aleft", "acenter", "aright"]).map(x => {
    const e = el("button", { type: "button", title: t[x], ariaLabel: t[x], onclick: () => align(x) }), a = { aright: [6, 20], acenter: [4, 16], aleft: [0, 14] }[x];
    e.innerHTML = `<svg viewBox="0 0 20 16" aria-hidden="true"><path d="M0 2h20M${a[0]} 8H${a[1]}M0 14h20"/></svg>`;
    return e;
  }));
  const put = ws => { select(ws); caret(); };
  const moved = p.some(w => { const c = get(w.id); return c.dx || c.dy || c.p; });
  const crossWords = p.filter(w => w.text && w.spans && w.spans.length);
  const crossed = crossWords.length > 0 && areWordsCrossed(crossWords);
  B.replaceChildren(
    el("h2", { dir: "auto", textContent: n == 1 && !pics ? p.find(w => w.text).text : n ? t.nwords(n) : pics ? some.size ? pics == 1 ? partname(p[0]) : t.nparts(pics) : t.wholepic : t.wholetable }),
    group(sides, ...matchMedia("(pointer:coarse)").matches ? [b("putit", () => { S.sel = new Set(p.map(w => w.id)); S.aim = true; mark(); bar(); caret(); })] : [], ...moved ? [b("reset", () => { keep(); change(p, o => ({ ...o, dx: 0, dy: 0, p: 0 })); bar(); caret(); })] : []),
    ...some.size ? [] : [group(b("down", () => shift("down")), ...top1(p).up ? [b("up", () => shift("up"))] : [], b("newpage", () => shift("page")))],
    ...n || some.size || p.some(w => w.table != null) ? [group(...n ? [b("wholeline", () => put(p.flatMap(line)))] : [], ...p.some(w => w.table != null) ? [b("wholetable", () => put(p.flatMap(tableof)))] : [], ...some.size ? [entire()] : [], b("many", () => { S.multi = !S.multi; bar(); }, false, S.multi))] : [],
    group(...inside ? [change2()] : [], ...n ? [b(crossed ? "uncrossout" : "crossout", () => toggleCrossout(crossWords), false, crossed), b("box_answer", () => toggleBox(crossWords)), ...hooks.title(S.hand) == S.hand ? [b("sp_fixword", () => hooks.openSplitter(S.hand, { word: p.filter(w => w.text).map(w => w.text).join(" "), q: p.find(w => w.text).text }))] : []] : [], other(), b("dropit", remove))
  );
}

async function toggleBox(words) {
  if (S.drawing) await S.drawing;
  if (S.writes || !S.doc || !words.length) return;
  letgo();
  const txt = $("words").value;
  const lineIdxs = new Set();
  for (const w of words) {
    const a = follow(Math.min(...w.spans.map(s => s[2])), S.doc.text, txt);
    lineIdxs.add(txt.slice(0, a).split("\n").length - 1);
  }
  if (!lineIdxs.size) return;
  const lines = txt.split("\n");
  const boxRe = /^([\s\u200e\u200f\u2066-\u2069]*(?:\[(?:center|left|right|وسط|يسار|يمين|at[ \t]+\d+(?:\.\d+)?|عند[ \t]+\d+(?:\.\d+)?)\][ \t]*)*)\[(?:box|مربع)\][ \t]*/i;
  const idxs = [...lineIdxs].sort((a, b) => a - b);
  const allBoxed = idxs.every(i => boxRe.test(lines[i] || ""));
  for (const i of idxs) {
    if (allBoxed) {
      lines[i] = lines[i].replace(boxRe, "$1");
    } else if (!boxRe.test(lines[i] || "")) {
      lines[i] = (S.L == "ar" ? "[مربع] " : "[box] ") + lines[i];
    }
  }
  const next = lines.join("\n");
  if (next === txt) return;
  const before = state2(), old = S.past;
  await quiet(next, () => { S.past = [...old, before]; S.ahead.length = 0; });
}

let crossPending = null;

function findCrossSpans(txt) {
  const out = [];
  const re = /~{2,}([^~\n]+?)~{2,}/g;
  let m;
  while ((m = re.exec(txt)) !== null) {
    out.push({
      start: m.index,
      end: m.index + m[0].length,
      inner: m[1],
    });
  }
  return out;
}

function wordTextRanges(words, txt) {
  if (!S.doc || !words || !words.length) return [];
  const rawRanges = words
    .filter(w => w.spans && w.spans.length)
    .map(w => {
      let a = follow(Math.min(...w.spans.map(s => s[2])), S.doc.text, txt);
      let b = follow(Math.max(...w.spans.map(s => s[3])), S.doc.text, txt);
      while (a < b && (txt[a] == " " || txt[a] == "\t")) a++;
      while (b > a && (txt[b - 1] == " " || txt[b - 1] == "\t")) b--;
      return [a, b];
    })
    .filter(([a, b]) => b > a)
    .sort((x, y) => x[0] - y[0]);
  const ranges = [];
  for (const [a, b] of rawRanges) {
    const prev = ranges[ranges.length - 1];
    if (prev && a >= prev[1] && /^[ \t]*$/.test(txt.slice(prev[1], a))) {
      prev[1] = Math.max(prev[1], b);
    } else if (!prev || a >= prev[1]) {
      ranges.push([a, b]);
    }
  }
  return ranges;
}

function areWordsCrossed(words) {
  if (!S.doc || !words || !words.length) return false;
  const txt = $("words").value;
  const ranges = wordTextRanges(words, txt);
  if (!ranges.length) return false;
  const spans = findCrossSpans(txt);
  return ranges.some(([a, b]) => spans.some(sp => a < sp.end && b > sp.start));
}

function closeCrossPopover(refreshCaret = true) {
  crossPending = null;
  if ($("crossbox") && !$("crossbox").hidden) {
    $("crossbox").hidden = true;
    if (refreshCaret) caret();
  }
}

// A word written by mistake, for a word that is crossed out without a correction: another word of the text near it,
// or the same word with a slip in it. Only signs of the text are used, so the handwriting has them.
const MISTAKE = "\u2063"; // an invisible sign in front of such a word, so that it goes away when the strike is taken back
function mistaken(word, txt, at) {
  if (/[$\\|\[\]]/.test(word)) return word; // a formula stays as it is
  const any = a => a[Math.floor(Math.random() * a.length)], signs = [...word.normalize("NFC")];
  if (/^[\d٠-٩.,٫]+$/.test(word)) {
    const spots = signs.map((c, i) => /\d|[٠-٩]/.test(c) ? i : -1).filter(i => i >= 0), i = any(spots);
    if (i == null) return word;
    const zero = /\d/.test(signs[i]) ? 48 : 0x660, had = signs[i].codePointAt(0) - zero;
    const pool = [...new Set([...txt].filter(c => /\d|[٠-٩]/.test(c) && c.codePointAt(0) >= zero && c.codePointAt(0) < zero + 10 && c.codePointAt(0) - zero != had))];
    signs[i] = pool.length ? any(pool) : signs[i];
    return pool.length ? signs.join("") : word + signs[i];
  }
  const arabic = /\p{Script=Arabic}/u.test(word), n = signs.length, near = [];
  for (const m of txt.matchAll(/(?<![\p{L}\p{N}\p{M}\\$_^{}])\p{L}[\p{L}\p{M}]*(?![\p{L}\p{N}\p{M}$_^{}])/gu)) {
    const w = m[0], k = [...w].length;
    if (w.toLowerCase() == word.toLowerCase() || /\p{Script=Arabic}/u.test(w) != arabic || k < 2 || Math.abs(k - n) > Math.max(2, n * .4)) continue;
    if ((txt.slice(0, m.index).match(/\$/g) || []).length % 2) continue; // inside a formula
    near.push([Math.abs(m.index - at), w]);
  }
  near.sort((a, b) => a[0] - b[0]);
  if (near.length) return any(near.slice(0, 8))[1];
  const i = n > 3 ? 1 + Math.floor(Math.random() * (n - 2)) : 0;
  if (n > 1 && signs[i] != signs[i + 1]) [signs[i], signs[i + 1]] = [signs[i + 1], signs[i]];
  else signs.splice(i, 0, signs[i]);
  return signs.join("");
}

async function confirmCrossPopover() {
  if (!crossPending) return;
  const { ranges } = crossPending;
  const rep = (($("crossrep") && $("crossrep").value) || "").trim().replace(/~+/g, "");
  closeCrossPopover(false);
  if (S.drawing) await S.drawing;
  if (S.writes || !S.doc) return;
  letgo();
  const txt = $("words").value;
  let next = txt;
  for (let i = ranges.length - 1; i >= 0; i--) {
    const [a, b] = ranges[i];
    if (a < 0 || b > next.length || b <= a) continue;
    // without a correction a wrong word is crossed out and the right one follows it. A comma or a dot stays at the end
    const [, inner, end] = /^([^]*?)([.,،؛;:!?؟]*)$/.exec(next.slice(a, b).replace(/~+/g, "")), word = inner || end;
    if (!word.trim()) continue;
    const after = rep ? i == ranges.length - 1 ? " " + rep : "" : " " + word;
    const wrong = rep ? word : MISTAKE + word.split(/(\s+)/).map(w => w.trim() ? mistaken(w, txt, a) : w).join("");
    next = next.slice(0, a) + "~~" + wrong + "~~" + after + (inner ? end : "") + next.slice(b);
  }
  if (next === txt) return;
  const before = state2(), old = S.past;
  await quiet(next, () => { S.past = [...old, before]; S.ahead.length = 0; });
}

async function toggleCrossout(words) {
  if (S.drawing) await S.drawing;
  if (S.writes || !S.doc || !words.length) return;
  const txt = $("words").value;
  const ranges = wordTextRanges(words, txt);
  if (!ranges.length) return;

  const existing = findCrossSpans(txt);
  const overlapping = existing.filter(sp => ranges.some(([a, b]) => a < sp.end && b > sp.start));
  if (overlapping.length) {
    closeCrossPopover(false);
    letgo();
    let next = txt;
    const sorted = [...overlapping].sort((x, y) => y.start - x.start);
    for (const sp of sorted) {
      if (sp.inner.startsWith(MISTAKE)) { // the wrong word was made up here: only the right one stays
        next = next.slice(0, sp.start) + next.slice(sp.end + (next[sp.end] == " " ? 1 : 0));
        continue;
      }
      const word = sp.inner.replace(/~+/g, ""), same = next.slice(sp.end).startsWith(" " + word) && !/^[\p{L}\p{N}\p{M}]/u.test(next.slice(sp.end + 1 + word.length));
      next = next.slice(0, sp.start) + word + next.slice(sp.end + (same ? word.length + 1 : 0)); // the same word written again goes too
    }
    if (next === txt) return;
    const before = state2(), old = S.past;
    await quiet(next, () => { S.past = [...old, before]; S.ahead.length = 0; });
    return;
  }

  // Not crossed out yet -> open non-blocking inline replacement popover right over the word
  crossPending = { ranges };
  S.quietly = 0;
  if ($("crossbox") && $("crossrep")) {
    $("crossrep").value = "";
    $("crossrep").placeholder = ranges.map(([a, b]) => txt.slice(a, b)).join(" ").slice(0, 60);
    $("crossbox").hidden = false;
    $("float").hidden = false;
    caret();
    requestAnimationFrame(() => {
      caret();
      $("crossrep").focus({ preventScroll: true });
    });
  }
}

// ---- lines: one goes down, up or to a new page, and all below it moves along. It is kept in the text as empty lines
const top1 = ws => ws.reduce((a, w) => w.page < a.page || w.page == a.page && w.y + w.h < a.y + a.h ? w : a);
const MARK = () => "--- " + S.t.pagemark + " ---";

async function quiet(text, then) {
  const y = scrollY, a = [...S.sel];
  $("desk").inert = true;
  $("words").value = text;
  const ok = await preview(false, !!S.doc.blanks, true);
  $("desk").inert = false;
  if (ok) {
    then();
    const on = new Set(a);
    S.sel = new Set(S.doc.words.filter(w => on.has(ispic(w) ? w.was || w.id : w.was)).map(w => w.id));
    draw();
    scrollTo(0, y);
  }
  return ok;
}

async function shift(how) {
  if (S.drawing) await S.drawing;
  if (S.writes || !chosen().length) return;
  let w = top1(chosen());
  S.sel = new Set(chosen().map(x => x.id));
  letgo();
  if ($("words").value != S.doc.text) {
    const id = w.id, mine = [...S.sel];
    if (!await preview()) return;
    w = S.doc.words.find(x => (ispic(x) ? x.id : x.was) == id);
    if (!w) return;
    S.sel = new Set(S.doc.words.filter(x => mine.includes(ispic(x) ? x.id : x.was)).map(x => x.id));
  }
  const before = { text: S.doc.text, sizes: { ...S.doc.sizes }, changes: new Map([...S.changes].map(([a, b]) => [a, { ...b }])) };
  const old = S.past, id = w.id;
  await trying("werr", async () => {
    const r = await call("move", { number: S.doc.number, id, text: S.doc.text, how, mark: MARK() });
    if (await quiet(r.text, () => { S.past = [...old, before]; })) {
      const e = S.doc.words.find(x => S.sel.has(x.id));
      if (e) {
        const b = e.el.getBoundingClientRect();
        if (b.top < 80 || b.bottom > innerHeight - 90) e.el.scrollIntoView({ block: "center" });
        e.el.focus({ preventScroll: true });
      }
    }
  });
}

const state2 = () => ({ text: S.doc.text, sizes: { ...S.doc.sizes }, changes: new Map([...S.changes].map(([a, b]) => [a, { ...b }])), at: S.pen ? follow(tip(), $("pen").value, S.doc.text) : null });

async function back2(from, to) {
  if (S.drawing) await S.drawing;
  if (S.writes || !S.doc || !from.length) return;
  const p = from.pop(), now = state2();
  if (p instanceof Map && from == S.past && $("words").value == S.doc.text || !(p instanceof Map) && p.text == S.doc.text && alike(p.sizes, S.doc.sizes)) {
    S.changes = p instanceof Map ? p : p.changes;
    to.push(now);
    place();
    dress();
    bar();
    caret();
    return;
  }
  if (p instanceof Map) return; // the text beside the page was changed since
  S.wanted = { text: p.text, sizes: p.sizes };
  if (p.text == S.doc.text) {
    await retype(true);
    if (!alike(p.sizes, S.doc.sizes)) return;
    to.push(now);
    S.changes = p.changes;
    return draw();
  }
  $("words").value = $("pen").value = p.text;
  S.spare = null;
  S.stale = true;
  await retype();
  if (S.doc.text != p.text) return;
  to.push(now);
  S.changes = p.changes;
  draw();
  if (S.pen && p.at != null) hold(Math.min(p.at, p.text.length));
  else if (S.pen) letgo();
}

const alike = (a, b) => JSON.stringify(Object.entries(a || {}).sort()) == JSON.stringify(Object.entries(b || {}).sort());
export const undo = () => back2(S.past, S.ahead);
export const redo = () => back2(S.ahead, S.past);

// one at a time: a second one, or saving, waits until the first is done
export async function preview(...how) {
  while (S.previewing) await S.previewing;
  const run = renew(...how);
  S.previewing = run.catch(() => {});
  try { return await run; } finally { S.previewing = null; }
}

async function renew(again = false, blanks = false, still = false) {
  if (S.drawing) await S.drawing;
  letgo();
  if (!$("words").value.trim()) { $("werr").textContent = S.t.needtext; return false; }
  const text = tidy($("words").value);
  if (text != $("words").value) $("words").value = text;
  let ok = false, lost = null;
  S.aim = false;
  S.writes = true;
  if (!still) { S.sel.clear(); bar(); waiting(); }
  hooks.tick();
  await trying("werr", async () => {
    const keepold = S.doc && S.doc.name == S.hand;
    const d = await call("preview", asked(text, { again, blanks: blanks || !!(keepold && S.doc.blanks && S.doc.text == text) })).catch(e => { lost = e.letters; if (lost) return null; throw e; });
    if (!d) return;
    await settle(d, text, blanks || !!(keepold && S.doc.blanks && S.doc.text == text));
    S.past = [];
    S.ahead = [];
    ok = true;
  }, $("preview"), $("pdf"), $("photo"));
  S.writes = false;
  S.wanted = null;
  hooks.tick();
  if (lost) await swaps(lost).catch(e => { $("werr").textContent = e.message; draw(); });
  else {
    draw();
    if (ok) {
      saveSoon();
      standing();
      if (innerWidth <= 860 && !still) $("desk").scrollIntoView({ block: "start" });
    }
  }
  if (ok && $("words").value != S.doc.text) live();
  return ok;
}

// a new version of the page takes over: words that stayed keep their picture, and all keep what the user did to them
async function settle(d, text, blanks, typing) {
  const old = S.doc && S.doc.name == S.hand ? new Map(S.doc.words.map(w => [w.id, w])) : new Map();
  const fresh = [], fix = S.wanted && S.wanted.fix || new Map(), ways = S.wanted && S.wanted.moved || {};
  // a new part of a drawing stands where the drawing was moved to
  const near2 = w => {
    const p = picof(w), was = (ways[p] || p) + ".", one = [...S.changes].find(([i, c]) => i.startsWith(was) && (c.dx || c.dy || c.p));
    if (!one) return null;
    const { dx, dy, p: far } = fix.get(one[0]) || one[1];
    fix.set("new", { ...PLAIN(), dx, dy, p: far });
    return "new";
  };
  for (const p of Object.values(d.pics)) if (!p.data) p.data = Object.values(S.doc.pics).find(q => q.n == p.n).data;
  const handed = () => {
    const next = new Map();
    for (const w of d.words) {
      const from = w.was || w.near || (ispic(w) ? near2(w) : w.table != null ? S.changes.has(w.id) && !w.text ? w.id : `t${w.table}.1` : null);
      const added = w.text && !w.was && !w.near;
      if (from && (fix.get(from) || S.changes.has(from))) {
        next.set(w.id, { ...(fix.get(from) || S.changes.get(from)), ...(old.get(from)?.page == w.page ? {} : { p: 0 }), ...(added ? PLAIN() : {}) });
      }
      if (added && typing && document.activeElement != $("words") && (S.style.c || S.style.t || S.style.d)) {
        next.set(w.id, { ...(next.get(w.id) || { dx: 0, dy: 0, p: 0 }), ...S.style });
      }
    }
    return next;
  };
  for (const w of d.words) {
    const a = old.get(w.was) || old.get(w.near) || (w.text ? null : old.get(w.id));
    if (!w.img) w.img = a.img;
    else if (!a || a.img != w.img) fresh.push(w.img);
    if (a) { w.before = a; if (a.img == w.img) w.face = a.face; }
  }
  const mine = S.paper;
  await dress(d, handed());
  if (typing) await Promise.all(fresh.map(ready));
  if (S.paper != mine) return;
  const next = handed(), used = new Set(), keepsel = typing && S.sel.size ? new Set(S.sel) : null;
  for (const w of d.words) {
    const e = w.before && w.before.el;
    delete w.before;
    if (e && !used.has(e) && e.isConnected) { used.add(e); own(e, w); }
  }
  if (keepsel) S.sel = new Set(d.words.filter(w => keepsel.has(ispic(w) ? w.was || w.id : w.was)).map(w => w.id));
  Object.assign(d, { blanks, name: S.hand, text });
  S.changes = next;
  S.doc = apart(d);
  S.stale = $("words").value != text;
  syncPageCountUI();
  if (typing) draw();
}

// the old preview goes away and its place shows what is happening
function waiting() {
  $("pages").replaceChildren(el("div", { className: "card", dir: "auto" }, el("h2", { id: "wnow" }), el("progress", { id: "wbar", max: 1 }), el("p", { className: "soft", id: "wwhy" })));
  hooks.shownow();
}

const thing = (sign, to) => to == "draw" ? S.t.drawn : ltr(to);

async function swaps(signs) {
  const t = S.t;
  const r = await call("swaps", { name: S.hand, signs }), pick = {};
  const rows = signs.map(x => {
    const box = el("div", { className: "swap", role: "radiogroup", ariaLabel: x }, el("b", { textContent: ltr(x) }));
    const add = (v, ...inside) => {
      const i = el("input", { type: "radio", name: "swap" + x, onchange: () => pick[x] = v });
      if (!(x in pick)) { pick[x] = v; i.checked = true; }
      box.append(el("label", {}, i, ...inside));
    };
    for (const o of r[x]) {
      const m = el("i"), k = Math.min(1, 30 / o.h, 70 / o.w);
      m.style.cssText = `width:${o.w * k}px;height:${o.h * k}px;mask:url("${o.img}") 0 0/100% 100%;-webkit-mask:url("${o.img}") 0 0/100% 100%`;
      add(o.to, m, el("span", { textContent: o.to == "draw" ? t.draw : ltr(o.to) + " " + t.instead }));
    }
    add("", el("span", { textContent: t.empty }));
    add("hand", el("span", { textContent: t.byhand }));
    return box;
  });
  const hands = l => { S.need = l; hooks.lack(); };
  $("pages").replaceChildren(el("div", { className: "card", id: "swaps", dir: S.L == "ar" ? "rtl" : "ltr" },
    el("h2", { textContent: t.swaptitle }),
    el("p", { className: "soft", textContent: t.swaphelp, style: "margin-bottom:14px" }),
    ...offer(signs).map(b => el("div", { style: "margin-bottom:16px" }, b)),
    ...rows,
    el("div", { className: "row", style: "margin-top:18px" },
      el("button", {
        type: "button", className: "b main", textContent: t.apply, onclick: async () => {
          try { await call("stand", { name: S.hand, signs: Object.fromEntries(signs.filter(x => pick[x] != "hand" && pick[x]).map(x => [x, pick[x]])) }); }
          catch (e) { return $("werr").textContent = e.message; }
          const mine = signs.filter(x => pick[x] == "hand");
          mine.length ? hands(mine) : preview(false, signs.some(x => !pick[x]));
        }
      }),
      el("button", { type: "button", className: "b", textContent: t.allhand, onclick: () => hands(signs) })
    )
  ));
  $("pdf").disabled = $("photo").disabled = true;
}

export async function standing() {
  let r;
  try { r = await call("stand", { name: S.hand, signs: {} }); } catch { return; }
  const B = $("standing");
  const k = hooks.title(S.hand) == S.hand ? Object.keys(r).filter(x => $("words").value.replace(/^(\s*\|[\s|:-]*|\s*-{3,}.*-{3,}\s*)$/gm, "").includes(x)) : [];
  B.hidden = !k.length;
  B.replaceChildren(
    el("span", { className: "soft", textContent: S.t.standing }),
    ...k.map(x => el("span", {}, ltr(x) + " ⟵ " + thing(x, r[x]), el("button", {
      type: "button", textContent: "✕", ariaLabel: S.t.remove + " " + x, onclick: async () => {
        await call("stand", { name: S.hand, signs: { [x]: null } });
        standing();
        if (S.doc) preview();
      }
    })))
  );
}

// ---- writing on the page itself. The text stays in the field on the side; the pen stands at a place of it.
// #pen is an invisible field at the pen, with the same text. It takes the keys, so all keyboards and languages work
const SPACE = .9; // as in writer.py
const NOTE = /^[\s\u200e\u200f\u2066-\u2069]*\[(?:center|right|left|وسط|يمين|يسار|(?:at|عند) ?\d{1,3})\][ \t]*/i;
const PAGEMARK = /^\s*-{3,}\s*(?:new page|صفحة جديدة)\s*-{3,}\s*$/i;
const HELD = /\u2066?(?:\$\$.+?\$\$|\$(?!\s)[^$\n]+?\$(?!\d))\u2069?/g;
const HIDDEN = /[\u0300-\u036f\u064b-\u065f\u0670\udc00-\udfff\u2063\u2066\u2069]/;

// how far a letter is from the start of its word, 0 to 1: where it was written, or, in older documents, as wide as the letters are in print
const part = (a, b, i, cuts) => i <= a ? 0 : i >= b ? 1 : cuts && cuts.length == b - a - 1 ? cuts[i - a - 1] : ruler.measureText(S.doc.text.slice(a, i)).width / (ruler.measureText(S.doc.text.slice(a, b)).width || 1);

// the same place in another version of the text
function follow(i, a, b) {
  if (a == b) return i;
  const m = Math.min(a.length, b.length);
  let p = 0, s = 0;
  while (p < m && a[p] == b[p]) p++;
  while (s < m - p && a[a.length - 1 - s] == b[b.length - 1 - s]) s++;
  return i <= p ? i : i >= a.length - s ? i + b.length - a.length : Math.min(i, b.length - s);
}

const rowat = i => { let r = null; for (const x of S.doc.rows) { if (x.lo > i) break; r = x; } return r || S.doc.rows[0]; };
const tip = () => { const P = $("pen"); return P.selectionDirection == "backward" ? P.selectionStart : P.selectionEnd; };

// a place of the text -> where that is on the page
function stand(i) {
  const r = rowat(i);
  if (!r) return null;
  i = Math.min(Math.max(i, r.lo), r.hi);
  let best = null, rank = 0, end = -1, next = null;
  for (const w of S.doc.words) if (w.row == r.key) for (const [x0, x1, a, b, left, , cuts] of w.spans) {
    if (a >= i && (!next || a < next.a)) next = { a, x: w.x + get(w.id).dx + (left ? x1 : x0) };
    const k = a < i && i <= b ? 3 : i == a ? 2 : b < i && b > end ? 1 : 0;
    if (!k || k < rank) continue;
    rank = k;
    end = b;
    const f = k == 3 ? part(a, b, i, cuts) : k == 2 ? 0 : 1, x = left ? x1 - f * (x1 - x0) : x0 + f * (x1 - x0), c = get(w.id);
    best = { w, rank, x: w.x + c.dx + x, y: w.y + w.base + c.dy, page: w.page + c.p };
  }
  const way = r.rtl ? -1 : 1, many = n => n > 0 ? (n * SPACE + .2) * S.doc.size : 0;
  if (best && rank == 1) {
    const from = best.x, room = next && (next.x - from) * way, x = from + way * (room > 0 ? room * (i - end) / (next.a - end) : many(i - end));
    best.x = way > 0 ? Math.max(from, Math.min(x, r.right)) : Math.min(from, Math.max(x, r.left));
  }
  best = best || { x: next ? next.x - way * (next.a - i) * SPACE * S.doc.size : r.x + way * (i - r.lo) * SPACE * S.doc.size, y: r.y, page: r.page, rank };
  best.x = Math.min(Math.max(best.x, 8), S.doc.W - 8);
  best.row = r;
  return best;
}

function inword(w, x) {
  const X = x - w.x - get(w.id).dx, off = s => Math.max(s[0] - X, X - s[1], 0);
  const [x0, x1, a, b, left, whole, cuts] = w.spans.reduce((m, s) => off(s) < off(m) ? s : m);
  let k = Math.min(1, Math.max(0, (X - x0) / Math.max(1, x1 - x0))), at = a, far = 9;
  if (left) k = 1 - k;
  if (whole) return k < .5 ? a : b;
  for (let i = a; i <= b; i++) {
    if (i > a && i < b && HIDDEN.test(S.doc.text[i])) continue;
    const d = Math.abs(part(a, b, i, cuts) - k);
    if (d < far) { far = d; at = i; }
  }
  return at;
}

function inrow(r, x) {
  let w = null, far = 1e9;
  for (const q of S.doc.words) {
    if (q.row != r.key || !q.spans.length || q.spans[0][2] < r.lo || q.spans[0][2] > r.hi) continue;
    const l = q.x + get(q.id).dx, d = Math.max(l - x, x - l - q.w, 0);
    if (d < far) { far = d; w = q; }
  }
  if (!w) return r.hi;
  const i = inword(w, x);
  return S.doc.text.slice(i, r.hi).trim() ? i : r.hi;
}

// a spot on the page -> a place in the text, or an empty spot: so many lines after a place
function hit(n, x, y) {
  const at = n * S.doc.per + Math.max(0, Math.min(S.doc.per - 1, Math.floor((y - S.doc.top) / S.doc.step + .72)));
  const on = S.doc.rows.filter(r => r.top <= at && at <= r.end);
  if (on.length) {
    const far = r => (r.cell == null ? 0 : Math.max(r.left - x, x - r.right, 0) * 4) + Math.abs(y + S.doc.step * .22 - r.y);
    const r = on.reduce((a, b) => far(b) < far(a) ? b : a);
    return r.cell == null && !S.doc.words.some(w => w.row == r.key) ? { i: r.stop, row: r, at, x } : { i: inrow(r, x) };
  }
  const pic = S.doc.held.find(r => r.top <= at && at <= r.end);
  const next = pic && S.doc.rows.find(r => r.lo > pic.stop && !S.doc.text.slice(pic.stop + 1, r.lo).includes("\n"));
  if (pic) return next ? { i: next.lo } : { i: pic.stop, lines: 1, at: pic.end + 1, x };
  const before = [...S.doc.rows, ...S.doc.held].filter(r => r.end < at).sort((a, b) => a.end - b.end).pop();
  return before ? { i: before.stop, lines: at - before.end, at, x } : { i: S.doc.rows[0] ? inrow(S.doc.rows[0], x) : 0 };
}

export function hold(i, j = i, text = $("words").value, near) {
  const P = $("pen");
  S.pen = true;
  if (P.value != text) P.value = text;
  P.focus({ preventScroll: true });
  P.setSelectionRange(Math.min(i, j), Math.max(i, j), j < i ? "backward" : "forward");
  S.last = [P.selectionStart, P.selectionEnd];
  S.burst.at = 0;
  if (!near) S.goal = null;
  S.quietly = 0;
  wear();
  bar();
  caret();
}

export function letgo() {
  $("menu").hidden = true;
  if (!S.pen) return;
  S.away = { base: $("words").value, text: $("pen").value, i: tip(), spare: S.spare };
  S.pen = false;
  S.spare = null;
  if (document.activeElement == $("pen")) $("pen").blur();
  bar();
  caret();
}

// new words look like the one the pen stands at
function wear() {
  const s = !S.spare && S.doc && stand(follow(tip(), $("pen").value, S.doc.text));
  S.style = PLAIN();
  if (s && s.w) { const { c, t, d } = get(s.w.id); Object.assign(S.style, { c, t: t || 0, d: d || 0 }); }
}

// put the pen where the user clicked. Empty lines, and a note when it is not at the side, go into the text with the first letter
function stick(o) {
  const v = $("words").value;
  S.spare = null;
  if (!o.at && o.at !== 0) return hold(o.i);
  const ml = S.doc.margin_left ?? S.doc.margin, mr = S.doc.margin_right ?? S.doc.margin;
  const room = S.doc.W - ml - mr, pc = Math.round((o.x - ml) / room * 100);
  const note = pc > 8 && pc < 92 ? "[" + (S.L == "ar" ? "عند " : "at ") + pc + "] " : "";
  const a = o.row ? v.lastIndexOf("\n", o.i - 1) + 1 : o.i, add = "\n".repeat(o.lines || 0) + note;
  const text = v.slice(0, a) + add + v.slice(o.i), i = a + add.length;
  const n = Math.floor(o.at / S.doc.per), y = S.doc.top + o.at % S.doc.per * S.doc.step;
  const r = o.row || S.doc.rows.filter(r => r.end < o.at).pop();
  S.spare = { text, i, page: n, y, x: note ? ml + room * pc / 100 : r && r.rtl ? S.doc.W - mr : ml };
  hold(i, i, text);
}

let lastclick = { at: -1e9 };
async function clicked(page, X, Y) {
  if (S.writes || !$("busy").hidden) return;
  const now = performance.now(), twice = now - lastclick.at < 450 && Math.hypot(X - lastclick.X, Y - lastclick.Y) < 14;
  lastclick = twice ? { at: -1e9 } : { at: now, X, Y };
  const n = [...$("pages").querySelectorAll(".page")].indexOf(page), R = page.getBoundingClientRect();
  if (!S.doc || $("words").value != S.doc.text) {
    document.body.classList.add("wait");
    try {
      if (S.drawing) await S.drawing;
      if (!S.doc && !$("words").value.trim()) await retype(true);
      else if (!S.doc || $("words").value != S.doc.text) await preview(false, false, !!S.doc);
    } finally {
      document.body.classList.remove("wait");
    }
  }
  if (!S.doc || $("words").value != S.doc.text || !S.doc.rows.length && !S.doc.held.length) return;
  if (twice) {
    const a = aimed();
    if ((S.pen || a == S.away) && vacant(a.text, a.i)) {
      S.spare = a.spare;
      hold(a.i, a.i, a.text);
      return openmenu();
    }
  } // the first click has put the pen here
  const z = S.doc.W / R.width;
  stick(hit(Math.min(n, S.doc.pages - 1), (X - R.left) * z, (Y - R.top) * z));
}

// what the pen stands at: the words in the marked part of the text, or the word at the pen
function under() {
  const P = $("pen"), a = follow(P.selectionStart, P.value, S.doc.text), b = follow(P.selectionEnd, P.value, S.doc.text);
  if (S.spare) return [];
  if (a != b) return S.doc.words.filter(w => w.spans.some(s => s[2] < b && s[3] > a));
  const s = stand(a);
  return s && s.w && s.rank > 1 ? [s.w] : [];
}

export function caret() {
  $("grip").hidden = true;
  frame2();
  const C = $("caret"), F = $("float"), P = $("pen"), show = S.pen && S.doc && S.view == "write" && !S.writes;
  C.hidden = !show;
  $("marks").replaceChildren();
  if (!show && !(S.doc && S.sel.size && S.view == "write" && !S.writes && !S.aim)) { F.hidden = true; closeCrossPopover(false); return; }
  const pages = $("pages").querySelectorAll(".page");
  if (!pages.length) return;
  const s = pages[0].clientWidth / S.doc.W;
  const box = (n, x, y, w, h) => { const g = pages[Math.min(pages.length - 1, Math.max(0, n))]; return { left: g.offsetLeft + x * s, top: g.offsetTop + y * s, width: w * s, height: h * s }; };
  const px = (e, b) => { for (const k in b) e.style[k] = b[k] + "px"; };
  let b;
  if (show) {
    const at = S.spare || stand(follow(tip(), P.value, S.doc.text));
    if (!at) return;
    const q = S.doc.size * (at.w && at.rank > 1 ? Math.max(.7, at.w.z) : 1);
    b = box(at.page, at.x, at.y - q * 2.1, 0, q * 2.9);
    px(C, { left: b.left, top: b.top, height: b.height });
    px(P, { left: b.left, top: b.top, height: b.height });
    C.style.animation = "none";
    C.offsetWidth;
    C.style.animation = "";
    const i = follow(P.selectionStart, P.value, S.doc.text), j = follow(P.selectionEnd, P.value, S.doc.text);
    if (i != j) for (const w of S.doc.words) for (const [x0, x1, a, z, left, , cuts] of w.spans) {
      if (a >= j || z <= i) continue;
      let f = part(a, z, Math.max(a, i), cuts), g = part(a, z, Math.min(z, j), cuts);
      if (left) [f, g] = [1 - g, 1 - f];
      const c = get(w.id), e = el("i");
      px(e, box(w.page + c.p, w.x + c.dx + x0 + f * (x1 - x0), w.y + w.base + c.dy - S.doc.size * w.z * 2, (g - f) * (x1 - x0), S.doc.size * w.z * 2.8));
      $("marks").append(e);
    }
  }
  if (S.sel.size) {
    const bs = chosen().map(w => { const c = get(w.id); return box(w.page + c.p, w.x + c.dx, w.y + c.dy, w.w, w.h); });
    const l = Math.min(...bs.map(q => q.left)), u = Math.min(...bs.map(q => q.top));
    b = { left: l, top: u, width: Math.max(...bs.map(q => q.left + q.width)) - l, height: Math.max(...bs.map(q => q.top + q.height)) - u };
  }
  if (S.sel.size && !S.aim && !$("pages").classList.contains("free")) {
    const ws = chosen().filter(w => w.text || ispic(w)), G = $("grip");
    if (ws.length) {
      const r = ws[0].row != null && rtlof(ws[0]);
      G.hidden = false;
      G.classList.toggle("rtl", r);
      px(G, { left: r ? b.left - 3 : b.left + b.width + 3, top: b.top + b.height + 3 });
    }
  }
  if (innerWidth <= 860) document.documentElement.style.setProperty("--bar", $("bar").offsetHeight + "px");
  F.hidden = S.aim || !!S.pulling || !chosen().length || !$("menu").hidden || S.quietly > Date.now() || $("pages").classList.contains("free");
  if (F.hidden || innerWidth <= 860) return;
  const o = $("pages").getBoundingClientRect(), low = innerWidth > 860 ? $("bar").getBoundingClientRect().bottom : 0;
  const fw = F.offsetWidth, fh = F.offsetHeight, most = $("pages").clientWidth - fw - 2, near = Math.min(Math.max(b.left + b.width / 2 - fw / 2, 2), most);
  let y = Math.max(b.top - fh - 7, Math.min(low + 2 - o.top, b.top - fh)), x = near;
  if (o.top + y < low + 2) y = b.top + b.height + 10;
  // beside a part of a drawing it stands where it covers the fewest other parts, so that the next one can be clicked
  const ids = new Set(chosen().filter(ispic).map(picof));
  if (ids.size) {
    const all = S.doc.words.filter(w => ispic(w) && ids.has(picof(w))).map(w => { const c = get(w.id); return [S.sel.has(w.id) ? 6 : 1, box(w.page + c.p, w.x + c.dx, w.y + c.dy, w.w, w.h)]; });
    const up = Math.min(...all.map(q => q[1].top)), end = Math.max(...all.map(q => q[1].top + q[1].height)), lo = low + 4 - o.top, hi = innerHeight - $("foot").offsetHeight - fh - 6 - o.top;
    if (!$("frame").hidden && !$("frame").classList.contains("held")) {
      const f = $("frame"), a = $("allof");
      all.push([9, { left: a.getBoundingClientRect().left - o.left, top: f.offsetTop - a.offsetHeight - 6, width: a.offsetWidth, height: a.offsetHeight + 6 }], [9, { left: f.offsetLeft + f.offsetWidth - 20, top: f.offsetTop + f.offsetHeight - 20, width: 40, height: 40 }]);
    }
    let best = 1e12;
    for (const v of [y, b.top - fh - 10, b.top + b.height + 14, up - fh - 12, end + 14, lo, hi]) {
      if (v < lo || v > hi) continue;
      for (const h of [near, 2, most]) {
        let cost = Math.abs(v - y) * 4 + Math.abs(h - near) * 4;
        for (const [k, q] of all) cost += k * Math.max(0, Math.min(h + fw, q.left + q.width) - Math.max(h, q.left)) * Math.max(0, Math.min(v + fh, q.top + q.height + 4) - Math.max(v, q.top - 4));
        if (cost < best) { best = cost; y = v; x = h; }
      }
    }
  } else if (!S.sel.size) {
    // while the pen writes beside a drawing, the bar never lies on that drawing
    const all = S.doc.words.filter(ispic).map(w => { const c = get(w.id); return box(w.page + c.p, w.x + c.dx, w.y + c.dy, w.w, w.h); });
    const free = v => !all.some(q => x < q.left + q.width && x + fw > q.left && v < q.top + q.height && v + fh > q.top);
    const v = [y, b.top + b.height + 10].find(free);
    if (v == null) { F.hidden = true; return; }
    y = v;
  }
  px(F, { left: x, top: y });
}

// ---- the size of words. A larger word takes more of its line, and what has no room left goes to the next one
const rtlof = w => !ispic(w) && w.spans.length > 0 && !!w.spans[0][4];
const keyof = w => ispic(w) ? picof(w) : w.id.split(".")[0];

function sizing(from, f) {
  const s = { ...S.doc.sizes };
  for (const [k, z] of from) {
    const v = Math.min(6, Math.max(.4, z * f));
    if (Math.abs(v - 1) < .04) delete s[k];
    else s[k] = Math.round(v * 100) / 100;
  }
  return s;
}

const sizesof = () => {
  const some = partly();
  return new Map(chosen().filter(w => w.text || ispic(w) && !some.has(w.id)).map(w => [keyof(w), w.z]));
};

async function grow(f) {
  while (S.drawing || S.previewing) await (S.drawing || S.previewing);
  if (S.doc && partly().size) return resized(f);
  const from = S.doc && sizesof();
  if (!from || !from.size || $("words").value != S.doc.text) return;
  snap(null);
  S.sel = new Set(chosen().map(w => w.id));
  S.wanted = { text: S.doc.text, sizes: sizing(from, f) };
  await retype(true);
  bar();
  caret();
}

const barlow = () => innerWidth > 860 || $("bar").hidden ? 0 : $("bar").offsetHeight + $("float").offsetHeight;

function seen() {
  const r = $("caret").getBoundingClientRect(), up = innerWidth > 860 ? $("bar").getBoundingClientRect().bottom + 8 : 8;
  const low = innerHeight - Math.max(barlow(), $("foot").getBoundingClientRect().height) - 12;
  if ($("caret").hidden) return;
  if (r.bottom > low) scrollBy(0, r.bottom - low + 30);
  else if (r.top < up) scrollBy(0, r.top - up - 30);
}

// what is typed is drawn at once; keys that come meanwhile are drawn together after that
const asked = (text, more) => ({
  name: S.hand, doc: S.paper, text, page: val("page"), paper: val("paper"),
  spacing: fitOverride ? fitOverride.spacing : val("big") * (val("paper") == "grid" ? .55 : 1),
  ...(fitOverride ? { size: fitOverride.size, margin: fitOverride.margin } : {}),
  look: val("look"), press: val("press"), rtl: S.L == "ar",
  diacritics: !!kept.diacritics,
  fatigue: !!kept.fatigue,
  pen_rules: penRulesPayload(),
  have: S.doc && S.doc.name == S.hand ? S.doc.number : 0,
  ...(S.wanted && tidy(S.wanted.text) == tidy(text) ? { ...S.wanted.sizes ? { sizes: S.wanted.sizes } : {}, ...S.wanted.moved ? { moved: S.wanted.moved } : {} } : {}),
  ...more
});
const here = () => S.paper + "/" + S.hand;

async function paint() {
  const text = $("words").value, mine = here(), mine2 = S.wanted;
  const long = !S.doc && text.length > 300 || S.doc && Math.abs(text.length - S.doc.text.length) > 300;
  if (long) hooks.tick();
  try {
    const d = await call("preview", asked(text, { typing: true, blanks: true, loud: long }));
    if (here() != mine || S.view != "write") return false;
    const known = S.doc && S.doc.blanks && d.lost.every(x => S.doc.lost.includes(x));
    await settle(d, text, known, true);
    if (S.wanted == mine2) S.wanted = null;
    if (here() != mine) return false;
    const lost = d.lost.length && !known;
    if (lost) { S.stale = true; mainstep(); }
    $("werr").className = "soft";
    $("werr").textContent = lost ? S.t.nosign(ltr(d.lost.join("  "))) : "";
    if (lost) $("werr").append(...offer(d.lost).map(b => el("div", { style: "margin-top:8px" }, b)));
    return true;
  } catch (e) {
    $("werr").className = "err";
    $("werr").textContent = e.message;
    if (!(e instanceof Bad)) console.error(e);
    return false;
  }
}

export function retype(first) {
  if (S.drawing && S.drawfor != here()) return S.drawing.then(() => retype(first));
  if (!S.drawing) S.drawfor = here();
  if (!S.drawing) S.drawing = (async () => {
    while (first || S.doc && S.view == "write" && ($("words").value != S.doc.text || S.wanted)) {
      first = false;
      if (!await paint()) break;
    }
  })().finally(() => { S.drawing = null; S.wanted = null; dress(); caret(); if (S.pen) seen(); });
  return S.drawing;
}

function typed(kind) {
  $("menu").hidden = true;
  const P = $("pen"), w = $("words"), now = Date.now(), was = w.value;
  if (P.value == was) return;
  if (now - S.burst.at > 1500 || kind != S.burst.kind || kind == "line") snap(follow(S.last[0], S.spare ? S.spare.text : was, S.doc.text));
  S.burst = { at: now, kind };
  w.value = P.value;
  if (S.spare && P.value != S.spare.text) S.spare = null;
  S.last = [P.selectionStart, P.selectionEnd];
  S.stale = true;
  S.goal = null;
  if (S.sel.size) { S.sel.clear(); mark(); }
  S.quietly = now + 700;
  clearTimeout(typed.t);
  typed.t = setTimeout(() => { bar(); caret(); }, 720);
  retype();
  caret();
}

// the text in the field was changed: the pages follow, and show the place that is being written
function example() {
  $("words").value = S.t.exampletext;
  live();
}

export function live() {
  const now = Date.now(), w = $("words");
  S.stale = true;
  saveSoon();
  extras();
  setFitStatus("");
  if (S.view != "write" || S.writes || !$("busy").hidden) return; // preview() comes back here when it ends
  if (S.doc && w.value == S.doc.text && !S.drawing) { S.stale = false; return bar(); }
  letgo();
  if (S.sel.size) { S.sel.clear(); mark(); }
  const big = S.doc && Math.abs(w.value.length - S.doc.text.length) > 20; // a paste is a step of its own
  if (S.doc && (now - S.burst.at > 1500 || S.burst.kind != "field" || big)) snap(null);
  S.burst = { at: big ? 0 : now, kind: "field" };
  clearTimeout(live.t);
  if (!S.slow) live.t = setTimeout(() => { if (S.drawing) { S.slow = true; cover(); hooks.tick(); } }, 900);
  return retype(!S.doc).finally(() => {
    if (S.drawing) return;
    clearTimeout(live.t);
    if (S.slow) { S.slow = false; cover(); }
    bar();
    if (document.activeElement == w && innerWidth > 860) watch();
  });
}

function watch() {
  if (!S.doc || S.doc.text != $("words").value || !S.doc.rows.length) return;
  const s = stand($("words").selectionStart), g = s && $("pages").querySelectorAll(".page")[s.page];
  if (!g) return;
  const y = g.getBoundingClientRect().top + s.y * g.clientWidth / S.doc.W;
  const up = $("bar").getBoundingClientRect().bottom + 40, low = innerHeight - $("foot").offsetHeight - 40;
  if (y < up || y > low) scrollBy(0, y - (up + low) / 2);
}

// the panel fills what the header and the line at the bottom leave
export function fit() {
  const s = document.documentElement.style;
  s.setProperty("--head", Math.max(0, $("write").getBoundingClientRect().top) + "px");
  s.setProperty("--low", $("foot").offsetHeight + 3 + "px");
}

function put(a, b, text, at) {
  const P = $("pen");
  P.setRangeText(text, a, b, "end");
  if (at != null) P.setSelectionRange(at, at);
}

// ---- lines, notes and tables as they stand in the text
function lineat(v, i) {
  const a = v.lastIndexOf("\n", i - 1) + 1, b = v.indexOf("\n", i) < 0 ? v.length : v.indexOf("\n", i), line = v.slice(a, b);
  return { a, b, line, note: (NOTE.exec(line) || [""])[0].length };
}

function tablerows(v, i) {
  const c = lineat(v, i);
  if (!ROW.test(c.line)) return null;
  const out = [c];
  for (let q = c; q.a > 0 && ROW.test((q = lineat(v, q.a - 1)).line);) out.unshift(q);
  for (let q = c; q.b < v.length && ROW.test((q = lineat(v, q.b + 1)).line);) out.push(q);
  return out.length > 1 ? out : null;
}

function cellsat(r) {
  const m = r.line.replace(/\$\$.+?\$\$|\$[^$\n]+\$/g, x => "x".repeat(x.length)), p = [...m.matchAll(/(?<!\\)\|/g)].map(x => x.index);
  return p.slice(1).map((q, k) => {
    const a = p[k] + 1, s = r.line.slice(a, q), lead = s.length - s.trimStart().length;
    const lo = s.trim() ? a + lead : a + (q - a > 1 ? 1 : 0), end = s.trim() ? a + s.trimEnd().length : lo;
    return { from: r.a + a, to: r.a + q, a: r.a + lo, b: r.a + Math.max(end, q - (/\s$/.test(s) ? 1 : 0)) };
  });
}

function cellat(v, i) {
  const rows = tablerows(v, i);
  if (!rows) return null;
  const body = rows.filter(r => !RULE.test(r.line)), n = body.findIndex(r => r.a <= i && i <= r.b);
  if (n < 0) return null;
  const cs = cellsat(body[n]), k = cs.findIndex(c => c.from <= i && i <= c.to);
  return k < 0 ? null : { ...cs[k], body, n, k, end: rows[rows.length - 1].b };
}

// Backspace and Delete at a formula, a page break, a note or the border of a cell. true: nothing happens; null: as usual
function erase(v, i, on) {
  const c = lineat(v, i), cell = cellat(v, i);
  for (const m of c.line.matchAll(HELD)) {
    const a = c.a + m.index, b = a + m[0].length;
    if (on ? i >= a && i < b : i > a && i <= b) return [a, b];
  }
  if (cell) return on ? i >= cell.b || null : i <= cell.a || null;
  if (!on) {
    if (i > c.a + c.note) return null;
    if (c.note) return [c.a, c.a + c.note];
    if (!c.a) return null;
    const p = lineat(v, c.a - 1);
    if (PAGEMARK.test(p.line) || PIC.test(p.line)) return [p.a, c.a];
    if (tablerows(v, c.a - 1)) return c.line.trim() || c.b == v.length && !c.a ? true : [c.a - 1, c.b, true];
    return null;
  }
  if (i < c.b) return null;
  if (c.b == v.length) return true;
  const q = lineat(v, c.b + 1);
  if (PAGEMARK.test(q.line) || PIC.test(q.line)) return [c.b, q.b];
  if (tablerows(v, c.b + 1)) return c.line.trim() ? true : [c.a, c.b + 1];
  return q.note ? [c.b, c.b + 1 + q.note] : null;
}

// cutting across the cells of a table keeps its borders
function cutout(v, i, j) {
  const s = v.slice(i, j), a = tablerows(v, i), b = tablerows(v, j);
  if (!s.includes("|") || !(a && i > a[0].a) && !(b && j < b[b.length - 1].b)) return "";
  return s.split("\n").map(l => RULE.test(l) && l.includes("-") ? l : l.replace(/(?:\\\||[^|])+/g, " ")).join("\n");
}

function newline() {
  const P = $("pen");
  let v = P.value, i = P.selectionStart, j = P.selectionEnd;
  const cell = cellat(v, i);
  if (cell) {
    const down = cell.body[cell.n + 1];
    if (down) { const c = cellsat(down); return hold((c[cell.k] || c[c.length - 1] || { b: down.b }).b); }
    const q = lineat(v, Math.min(v.length, cell.end + 1));
    if (cell.end < v.length && !q.line.trim()) return hold(q.a);
    put(cell.end, cell.end, "\n");
    return typed("line");
  }
  if (i == j && S.sel.size == 1 && v == S.doc.text) {
    const s = chosen()[0].spans;
    if (s.length) {
      const a = Math.min(...s.map(x => x[2])), b = Math.max(...s.map(x => x[3]));
      if (i > a && i < b) i = j = a;
    }
  } // a word was clicked: the line breaks before it
  if (i != j) { v = v.slice(0, i) + cutout(v, i, j) + v.slice(j); }
  const c = lineat(v, i), note = c.line.slice(0, c.note);
  let at;
  if (!c.line.slice(c.note).trim()) { v = v.slice(0, c.a) + "\n" + note + v.slice(c.b); at = c.a + 1 + c.note; }
  else if (!c.line.slice(c.note, i - c.a).trim()) { v = v.slice(0, c.a) + "\n" + v.slice(c.a); at = i + 1; }
  else { const a = v.slice(0, i).replace(/ $/, ""); v = a + "\n" + note + v.slice(i).replace(/^ /, ""); at = a.length + 1 + c.note; }
  P.value = v;
  P.setSelectionRange(at, at);
  typed("line");
}

function jump(back) {
  const v = $("pen").value, c = cellat(v, tip());
  if (!c) return false;
  const all = c.body.flatMap(cellsat), k = all.findIndex(x => x.a == c.a && x.b == c.b) + (back ? -1 : 1);
  if (all[k]) hold(all[k].b);
  else if (!back) newline();
  return true;
}

// up and down go by what is on the page, not by the lines of the text
function climb(d, more) {
  const P = $("pen"), now = S.spare || stand(follow(tip(), P.value, S.doc.text)), v = r => r.page * S.doc.H + r.y;
  if (!now) return;
  const y0 = S.spare ? v(S.spare) : v(now.row), x = S.goal == null ? now.x : S.goal, rows = S.doc.rows.filter(r => (v(r) - y0) * d > S.doc.step * .4);
  if (!rows.length) return;
  const y1 = (d < 0 ? Math.max : Math.min)(...rows.map(v));
  const r = rows.filter(r => Math.abs(v(r) - y1) < S.doc.step * .3).reduce((a, b) => Math.max(b.left - x, x - b.right, 0) < Math.max(a.left - x, x - a.right, 0) ? b : a);
  go2(inrow(r, x), more, x);
}

function go2(i, more, x) {
  const P = $("pen"), a = P.selectionDirection == "backward" ? P.selectionEnd : P.selectionStart;
  if (S.spare) { S.spare = null; more = false; }
  S.sel.clear();
  mark();
  S.goal = x;
  hold(more ? a : i, i, $("words").value, x != null);
  seen();
}

// a place inside a note, a formula or a border is no place for the pen: go on in the same direction
function legal(i, d) {
  const inside = S.doc.words.flatMap(w => w.spans).find(s => s[5] && s[2] < i && i < s[3]);
  if (inside) return d > 0 ? inside[3] : inside[2];
  if (S.doc.rows.some(r => r.lo <= i && i <= r.hi)) return i;
  const on = S.doc.rows.find(r => r.lo > i), off = S.doc.rows.filter(r => r.hi < i).pop();
  if (!on && !off) return i;
  return d > 0 ? on ? on.lo : off.hi : off ? off.hi : on.lo;
}

function moved() {
  const P = $("pen");
  if (!S.pen || document.activeElement != P) return;
  const s = P.selectionStart, e = P.selectionEnd;
  if (s == S.last[0] && e == S.last[1]) return;
  const d = s + e > S.last[0] + S.last[1] ? 1 : -1;
  if (S.spare && P.value == S.spare.text) {
    const at = Math.min(S.spare.i, $("words").value.length);
    S.spare = null;
    return hold(legal(follow(d > 0 ? at : Math.max(0, at - 1), $("words").value, S.doc.text), d));
  }
  S.last = [s, e];
  if (P.value == S.doc.text && s == e) {
    const i = legal(s, d);
    if (i != s) { P.setSelectionRange(i, i); S.last = [i, i]; }
  }
  if (S.sel.size) { S.sel.clear(); mark(); }
  S.goal = null;
  S.burst.at = 0;
  S.quietly = 0;
  wear();
  caret();
  seen();
  clearTimeout(moved.t);
  moved.t = setTimeout(bar, 120);
}

// thickness, darkness and color: of the chosen words, or of the word at the pen and what is written next
function restyle(fn) {
  const ws = chosen();
  if (ws.length) { keep(); change(ws, fn); }
  if (S.pen) { const { c, t, d } = fn({ ...get(""), ...S.style }); S.style = { c, t, d }; $("pen").focus({ preventScroll: true }); }
  bar();
  caret();
}

const weight = (k, by) => restyle(c => ({ ...c, [k]: Math.max(-3, Math.min(3, (c[k] || 0) + by)) }));

// removes the chosen words from the text
export function remove() {
  if (!S.doc || S.drawing || $("words").value != S.doc.text) return;
  const some = partly();
  if (some.size) return removeparts(some);
  let v = S.doc.text;
  const at = chosen().flatMap(w => w.spans).map(s => [s[2], s[3]])
    .concat([...new Set(chosen().filter(ispic).map(picof))].flatMap(p => {
      const l = picline(v, p);
      return l ? [l[1] < v.length ? [l[0], l[1] + 1] : l[0] ? [l[0] - 1, l[1]] : l] : [];
    }))
    .sort((a, b) => b[0] - a[0]);
  if (!at.length) return;
  hold(at[at.length - 1][0]);
  for (const [a, b] of at) v = v.slice(0, a) + v.slice(v[b] == " " && v[b - 1] != "\n" ? b + 1 : b);
  const i = at[at.length - 1][0];
  $("pen").value = v;
  $("pen").setSelectionRange(i, i);
  S.burst.at = 0;
  typed("out");
}

// ---- the menu of an empty line: a table, a drawing or a picture of one. And where such a thing goes in the text
const vacant = (v, i) => { const c = lineat(v, i); return !c.line.slice(c.note).trim() && !tablerows(v, i); };

export function aimed() {
  const w = $("words"), P = $("pen");
  return S.pen ? { base: w.value, text: P.value, i: tip(), spare: S.spare } : S.away && S.away.base == w.value ? S.away : { base: w.value, text: w.value, i: w.selectionStart };
}

function shut() {
  $("menu").hidden = true;
  caret();
}

function openmenu() {
  const t = S.t, at = aimed(), M = $("menu");
  const b = (k, fn) => el("button", { type: "button", role: "menuitem", onclick: () => { shut(); fn(at); } }, icon(k), el("span", { textContent: t[k] }));
  M.replaceChildren(b("table", opentable), b("drawing", x => drawopen(null, x)), b("picture", x => pickpic(x)));
  M.hidden = false;
  caret();
  const c = $("caret"), B = $("board"), x = parseFloat(c.style.left), y = parseFloat(c.style.top), h = parseFloat(c.style.height);
  const low = innerHeight - $("foot").offsetHeight - B.getBoundingClientRect().top;
  M.style.left = Math.max(2, Math.min(x - (S.L == "ar" ? M.offsetWidth - 14 : 14), B.clientWidth - M.offsetWidth - 2)) + "px";
  M.style.top = (y + h + 8 + M.offsetHeight > low ? Math.max(2, y - M.offsetHeight - 8) : y + h + 8) + "px";
}

// puts lines into the text: in the place of an empty line, or after the one the pen is in. The pen goes on below them
export async function block(lines, at) {
  const v = at.text, rows = tablerows(v, at.i), c = rows ? rows[rows.length - 1] : lineat(v, at.i), free = vacant(v, at.i);
  const before = free ? v.slice(0, c.a) : v.slice(0, c.b) + "\n", rest = v.slice(c.b) || "\n";
  if (ROW.test(lines[0])) {
    if (ROW.test(before.slice(0, -1).split("\n").pop())) lines = ["", ...lines];
    if (ROW.test(rest.split("\n")[1] || "")) lines = [...lines, ""];
  }
  const top = before + lines.join("\n"), n = top.split("\n").length;
  return retext(tidy(top + rest), n);
}

async function retext(text, n) {
  const w = $("words");
  while (S.drawing || S.previewing) await (S.drawing || S.previewing);
  if (S.pen) letgo();
  w.value = text;
  S.away = null;
  S.burst.at = 0;
  await live();
  if (!S.doc || S.doc.text != w.value || S.view != "write") return;
  const i = w.value.split("\n").slice(0, n).join("\n").length + 1;
  if (n != null && S.doc.rows.length && i <= w.value.length) { hold(legal(i, 1)); seen(); }
}

function otherhand(n) {
  letgo();
  S.ahead = [];
  S.hand = S.paperhand = n;
  S.doc = null;
  S.changes = new Map();
  S.style = PLAIN();
  S.past = [];
  S.sel.clear();
  S.stale = true;
  whose();
  draw();
  standing();
  saveSoon();
  if ($("words").value.trim()) live();
  else call("warm", { name: S.hand }).catch(() => {});
}

// a handwriting without the letters of this language: one of the ready ones has them
function offer(lost) {
  const x = lost.join(""), count = r => (x.match(r) || []).length;
  const ar = count(/[\u0621-\u064a]/g) > 3, en = count(/[A-Za-z]/g) > 5;
  const n = ar || en && /[\u0621-\u064a]/.test($("words").value) ? "sample-arabic-2" : en ? "sample-english" : "";
  if (!n || n == S.hand || !hooks.libs().includes(n) && !S.state.hands.some(h => h.name == n)) return [];
  return [el("button", {
    type: "button", className: "b", textContent: S.t.useready(hooks.title(n)), onclick: () => trying("werr", async () => {
      await call("borrow", { name: n }).catch(() => {});
      S.state = await call("state");
      otherhand(n);
    })
  })];
}

const give = (b, name) => {
  const a = el("a", { href: URL.createObjectURL(b), download: S.hand.replace(/\s+/g, "-") + name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
};

// what to do with the sheet after printing: after every save until it is turned off, and from its button
export function tips(saved) {
  $("tipshelp").hidden = !saved;
  $("tiplist").replaceChildren(...S.t.tiplist.map(([a, b]) => el("li", {}, el("b", { textContent: a }), el("span", { textContent: b }))));
  $("tipsoff").checked = !!SAVED.notips;
  if (!$("tipbox").open) $("tipbox").showModal();
  $("tipsok").focus({ preventScroll: true });
  $("tipbox").scrollTop = 0;
}

const saving = make => async () => {
  while (S.drawing || S.previewing) await (S.drawing || S.previewing);
  if (S.stale && !await preview()) return;
  trying("werr", async () => {
    hooks.tick();
    await make({ number: S.doc.number, name: S.hand, color: S.ink, changes: plainchanges(), diacritics: !!kept.diacritics, fatigue: !!kept.fatigue, pen_rules: penRulesPayload() });
    $("werr").textContent = S.t.downloaded;
    $("werr").className = "soft";
    if (!SAVED.notips) tips(true);
  }, $("pdf"), $("photo"));
};

export function initEditor() {
  $("textfile").onchange = e => { const f = e.target.files[0]; e.target.value = ""; if (f) attach(f); };
  $("stopread").onclick = () => { S.extracting++; lock(false); $("preview").disabled = false; $("pdf").disabled = $("photo").disabled = !S.doc; $("words").focus(); };

  $("addtable").onclick = () => opentable(aimed());
  $("rowmore").onclick = () => { grid.push(grid[0].map(() => "")); showcells(grid.length - 1); };
  $("rowless").onclick = () => { grid.pop(); showcells(grid.length - 1); };
  $("colmore").onclick = () => { grid.forEach(r => r.push("")); showcells(0, grid[0].length - 1); };
  $("colless").onclick = () => { grid.forEach(r => r.pop()); showcells(0, grid[0].length - 1); };
  if ($("mergeright")) {
    $("mergeright").onclick = () => {
      const [r, c] = activeCell;
      if (r >= 0 && r < grid.length && c >= 0 && c + 1 < grid[r].length) {
        grid[r][c + 1] = "[<]";
        showcells(r, c);
      }
    };
  }
  if ($("mergedown")) {
    $("mergedown").onclick = () => {
      const [r, c] = activeCell;
      if (r >= 0 && r + 1 < grid.length && c >= 0 && c < grid[r].length) {
        grid[r + 1][c] = "[^]";
        showcells(r, c);
      }
    };
  }
  if ($("unmerge")) {
    $("unmerge").onclick = () => {
      const [r, c] = activeCell;
      if (r < 0 || r >= grid.length || c < 0 || c >= grid[r].length) return;
      const cur = grid[r][c].trim();
      if (cur == "[<]" || cur == "[^]") {
        grid[r][c] = "";
      } else {
        for (let cc = c + 1; cc < grid[r].length && grid[r][cc].trim() == "[<]"; cc++) grid[r][cc] = "";
        for (let rr = r + 1; rr < grid.length && grid[rr][c].trim() == "[^]"; rr++) {
          grid[rr][c] = "";
          for (let cc = c + 1; cc < grid[rr].length && (grid[rr][cc].trim() == "[<]" || grid[rr][cc].trim() == "[^]"); cc++) {
            grid[rr][cc] = "";
          }
        }
      }
      showcells(r, c);
    };
  }
  $("tableno").onclick = () => $("tabled").close();
  $("tableok").onclick = () => {
    if (!grid.flat().join("").trim()) return showcells();
    const out = grid.map(r => "| " + r.map(c => c.trim().split(/(\$[^$]+\$)/).map((p, i) => i % 2 ? p : p.replace(/\|/g, "\\|")).join("")).join(" | ") + " |");
    out.splice(1, 0, "|" + "---|".repeat(grid[0].length));
    $("tabled").close();
    if (!spot) return block(out, tablespot);
    const ls = tablespot.text.split("\n");
    ls.splice(spot.a, spot.b - spot.a + 1, ...out);
    retext(tidy(ls.join("\n")), spot.a + out.length);
  };

  addEventListener("pagehide", () => { const w = mywork(); if (w && w != S.savedas && !S.writes) navigator.sendBeacon(base + "/work", w); });

  $("desk").addEventListener("pointerdown", v => {
    const sheetof = v.target.closest(".page");
    if (v.button || v.target.closest("#bar,.card,#float,#menu,#grip,.example,#frame")) return;
    if (!S.doc) { if (sheetof) { v.preventDefault(); clicked(sheetof, v.clientX, v.clientY); } return; }
    if (S.aim) { v.preventDefault(); v.stopPropagation(); return putAt(v); }
    const on = v.target.closest(".word"), w = pick(v.clientX, v.clientY);
    if (w && w.el != on && (ispic(w) || on)) { v.stopPropagation(); return grab(w.el, v); }
    const add = v.ctrlKey || v.metaKey || v.shiftKey || S.multi, inside = !w && !add && picat2(v.clientX, v.clientY);
    if (inside) { v.stopPropagation(); select(mates(inside)); caret(); return grab(mates(inside)[0].el, v, true); }
    if (on) { if (w || !ispic(on.w)) return; v.stopPropagation(); }
    if (!add) select([]);
    if (v.pointerType == "touch" && !S.multi && sheetof) {
      const up = u => {
        removeEventListener("pointerup", up);
        removeEventListener("pointercancel", up);
        if (u.type == "pointerup" && Math.hypot(u.clientX - v.clientX, u.clientY - v.clientY) < 10) { $("pen").inputMode = "text"; clicked(sheetof, u.clientX, u.clientY); }
      };
      addEventListener("pointerup", up);
      addEventListener("pointercancel", up);
      return;
    }
    if (v.pointerType == "touch" && !S.multi || !$("pages").querySelector(".page")) return;
    v.preventDefault();
    document.activeElement.blur();
    const P = $("pages"), before = new Set(S.sel), band = el("div", { id: "band" }), x0 = v.clientX, y0 = v.clientY + scrollY;
    let liveDrag = false;
    const move = m => {
      const o = P.getBoundingClientRect(), y1 = m.clientY + scrollY, l = Math.min(x0, m.clientX), r = Math.max(x0, m.clientX), u = Math.min(y0, y1) - scrollY, d = Math.max(y0, y1) - scrollY;
      if (!liveDrag) { if (Math.hypot(m.clientX - x0, y1 - y0) < 5) return; liveDrag = true; P.append(band); }
      Object.assign(band.style, { left: l - o.left + "px", top: u - o.top + "px", width: r - l + "px", height: d - u + "px" });
      S.sel = new Set(before);
      for (const w of S.doc.words) {
        if (isbox(w)) continue;
        const b = w.el.getBoundingClientRect();
        if (ispic(w) ? b.left >= l - 2 && b.right <= r + 2 && b.top >= u - 2 && b.bottom <= d + 2 : b.left < r && b.right > l && b.top < d && b.bottom > u) S.sel.add(w.id);
      }
      mark();
      caret();
      if (m.clientY > innerHeight - 80) scrollBy(0, 14);
      if (m.clientY < 70) scrollBy(0, -14);
    };
    const end = () => {
      removeEventListener("pointermove", move);
      removeEventListener("pointerup", end);
      removeEventListener("pointercancel", end);
      band.remove();
      bar();
      caret();
      if (!liveDrag && !add) { if (sheetof) { $("pen").inputMode = "text"; clicked(sheetof, v.clientX, v.clientY); } else letgo(); }
    };
    addEventListener("pointermove", move);
    addEventListener("pointerup", end);
    addEventListener("pointercancel", end);
  }, true);

  $("grip").onpointerdown = async e => {
    if (e.button) return;
    e.preventDefault();
    e.stopPropagation();
    const G = $("grip"), x0 = e.clientX, y0 = e.clientY, ws = chosen(), bs = ws.map(w => w.el.getBoundingClientRect()), side = ws[0] && rtlof(ws[0]) ? -1 : 1;
    if (S.writes || S.drawing || !ws.length || $("words").value != S.doc.text) return;
    const some = partly(ws), from = sizesof(), one = some.size && inshape(ws);
    const span = (one ? .5 : 1) * (Math.max(24, Math.max(...bs.map(b => b.right)) - Math.min(...bs.map(b => b.left))) + Math.max(16, Math.max(...bs.map(b => b.bottom)) - Math.min(...bs.map(b => b.top))));
    const label = el("b", { dir: "ltr" });
    let begun = false, f = 1;
    G.setPointerCapture(e.pointerId);
    G.onpointermove = m => {
      const d = (m.clientX - x0) * side + m.clientY - y0;
      if (!begun) { if (Math.abs(d) < 4) return; begun = true; S.pulling = true; if (!some.size) snap(null); G.append(label); $("float").hidden = true; }
      if (some.size) {
        f = Math.min(6, Math.max(.25, 1 + d / span));
        label.textContent = Math.round(f * 100) + "%";
        const l = Math.min(...bs.map(b => b.left)), u = Math.min(...bs.map(b => b.top));
        ws.forEach((w, n) => { if (some.has(w.id)) { w.el.style.transformOrigin = one ? "center" : `${l - bs[n].left}px ${u - bs[n].top}px`; w.el.style.transform = `scale(${f})`; } });
        return;
      }
      f = Math.max(.1, 1 + d / span);
      const sizes = sizing(from, f);
      label.textContent = Math.round((sizes[[...from.keys()][0]] || 1) * 100) + "%";
      if (!alike(sizes, (S.wanted || S.doc).sizes)) { S.wanted = { text: S.doc.text, sizes }; retype(); }
    };
    G.onpointerup = G.onpointercancel = async () => {
      G.onpointermove = G.onpointerup = G.onpointercancel = null;
      if (begun && some.size) await resized(f);
      ws.forEach(w => { if (w.el) w.el.style.transform = ""; });
      while (S.drawing) await S.drawing;
      S.pulling = null;
      label.remove();
      bar();
      caret();
      saveSoon();
    };
  };

  addEventListener("scroll", () => { if (S.view == "write") fit(); }, { passive: true });
  addEventListener("resize", fit);

  {
    const P = $("pen");
    P.addEventListener("input", e => typed((e.inputType || "").startsWith("delete") ? "out" : /^\s$/.test(e.data || "") ? "space" : "in"));
    document.addEventListener("selectionchange", moved);
    P.addEventListener("keyup", moved);
    P.addEventListener("beforeinput", e => {
      const how = e.inputType, v = P.value, i = P.selectionStart, j = P.selectionEnd;
      if (how == "insertLineBreak" || how == "insertParagraph") { e.preventDefault(); return newline(); }
      if (how.startsWith("history")) { e.preventDefault(); return how == "historyUndo" ? undo() : redo(); }
      if (e.isComposing) return;
      if (i != j) { const keepStr = cutout(v, i, j); if (keepStr) { e.preventDefault(); put(i, j, keepStr, i); typed("out"); } return; }
      if (how == "deleteContentBackward" || how == "deleteContentForward") {
        const r = erase(v, i, how.endsWith("Forward"));
        if (r) {
          e.preventDefault();
          if (r !== true) {
            put(r[0], r[1], "");
            if (r[2]) { const c = cellsat(tablerows(P.value, r[0]).filter(x => !RULE.test(x.line)).pop()).pop(); P.setSelectionRange(c.b, c.b); }
            typed("out");
          }
        }
        return;
      }
      if (e.data && e.data.includes("|") && cellat(v, i)) { e.preventDefault(); put(i, j, e.data.replace(/\|/g, "\\|")); typed("in"); }
    });
    P.addEventListener("paste", e => {
      if (!cellat(P.value, P.selectionStart)) return;
      e.preventDefault();
      put(P.selectionStart, P.selectionEnd, e.clipboardData.getData("text/plain").replace(/\s*\n\s*/g, " ").replace(/\|/g, "\\|"));
      typed("paste");
    });
    P.addEventListener("keydown", e => {
      const k = e.key, mod = e.ctrlKey || e.metaKey, done = () => { e.preventDefault(); e.stopPropagation(); };
      if (e.isComposing) return;
      if (k == "Escape") { done(); if (!$("menu").hidden) return shut(); select([]); letgo(); }
      else if (!$("menu").hidden && (k == "ArrowDown" || k == "Tab")) { done(); $("menu").firstChild.focus(); }
      else if (mod && e.code == "KeyZ") { done(); e.shiftKey ? redo() : undo(); }
      else if (mod && e.code == "KeyY") { done(); redo(); }
      else if (mod && k == "Enter") { done(); preview(); }
      else if (e.altKey && k.startsWith("Arrow")) { done(); const a = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[k], s = e.shiftKey ? 30 : 6; nudge(a[0] * s, a[1] * s, e.repeat); }
      else if (k == "ArrowUp" || k == "ArrowDown") { done(); climb(k == "ArrowUp" ? -1 : 1, e.shiftKey); }
      else if ((k == "Home" || k == "End") && !mod) { done(); const r = rowat(follow(tip(), P.value, S.doc.text)); go2(k == "Home" ? r.lo : r.hi, e.shiftKey); }
      else if (k == "Tab" && jump(e.shiftKey)) done();
    });
    P.addEventListener("blur", () => setTimeout(() => {
      const a = document.activeElement;
      if (S.pen && a != P && $("menu").hidden && document.hasFocus() && !(a && a.closest("#float,#bar,#menu"))) letgo();
    }));
    for (const x of ["bar", "float"]) $(x).addEventListener("pointerdown", e => { if (S.pen && !e.target.closest("input")) e.preventDefault(); });
    addEventListener("resize", caret);
  }

  $("menu").onpointerdown = e => e.preventDefault();
  $("menu").onkeydown = e => {
    const all = [...$("menu").children], d = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (e.key == "Escape") { e.preventDefault(); e.stopPropagation(); shut(); if (S.pen) $("pen").focus({ preventScroll: true }); }
    else if (d) { e.preventDefault(); all[(all.indexOf(document.activeElement) + d + all.length) % all.length].focus(); }
  };
  document.addEventListener("pointerdown", e => { if (!$("menu").hidden && !e.target.closest("#menu")) shut(); }, true);

  $("preview").onclick = () => preview();
  if ($("cleanpaste")) {
    $("cleanpaste").onclick = async () => {
      const raw = $("words").value;
      if (!raw.trim()) { $("werr").textContent = S.t.needtext; return; }
      await trying("werr", async () => {
        const r = await call("sanitize", { text: raw, keep_headings: true });
        $("words").value = tidy(r.text);
        S.stale = true;
        live();
        saveSoon();
      }, $("cleanpaste"));
    };
  }
  async function runFitPages(targetOverride = null) {
    if (fitBusy) return;
    setFitStatus("");
    $("werr").textContent = "";
    const raw = $("words").value;
    if (!raw.trim()) {
      $("werr").className = "err";
      $("werr").textContent = S.t.needtext;
      syncPageCountUI();
      return;
    }
    const parsed = targetOverride != null ? targetOverride : (parseInt($("fitpages").value, 10) || 1);
    const target = Math.max(1, Math.min(100, parsed));
    $("fitpages").value = String(target);
    if ((S.stale || !S.doc) && !await preview(false, true, true)) return; // the letters on the page are the ones that are measured
    fitBusy = true;
    setFitStatus(S.t.wait_fit);
    syncPageCountUI();
    $("preview").disabled = true;
    try {
      let resp;
      try {
        resp = await fetch(base + "/fit-pages", {
          method: "POST",
          body: JSON.stringify({
            name: S.hand,
            doc: S.paper,
            press: val("press"),
            rtl: S.L == "ar",
            text: tidy($("words").value),
            target_pages: target,
            paper: val("paper"),
            page: val("page"),
            spacing: val("big") * (val("paper") == "grid" ? .55 : 1),
            look: val("look"),
            fatigue: !!kept.fatigue,
            pen_rules: penRulesPayload(),
            diacritics: !!kept.diacritics,
            blanks: true,
          }),
        });
      } catch {
        $("lost").textContent = S.t.gone;
        $("lost").hidden = false;
        throw new Bad(S.t.gone);
      }
      const data = await resp.json().catch(() => ({ error: String(resp.status) }));
      if (!resp.ok) {
        const errCode = String(data.error || "");
        if (errCode == "too_much_content" || (errCode.includes("cannot fit") && (!S.doc || S.doc.real >= target))) {
          setFitStatus(S.t.fit_too_much(data.target_pages || target, data.min_pages || null), "is-err");
        } else if (errCode == "too_little_content" || (errCode.includes("cannot fit") && S.doc && S.doc.real < target)) {
          setFitStatus(S.t.fit_too_little(data.target_pages || target, data.max_pages || null), "is-err");
        } else {
          setFitStatus(said(data), "is-err");
        }
        return;
      }
      fitOverride = { spacing: data.spacing_mm, size: data.size_mm, margin: data.margin_mm };
    } catch (e) {
      setFitStatus(e.message, "is-err");
      return;
    } finally {
      fitBusy = false;
      $("preview").disabled = false;
      syncPageCountUI();
    }
    const past = S.past;
    if (!await preview(false, true, true)) return;
    S.past = past;
    bar();
    saveSoon();
    if (S.doc.real == target) setFitStatus(S.t.fit_done(target), "is-ok");
  }

  if ($("fitminus")) {
    $("fitminus").onclick = () => {
      const cur = parseInt($("fitpages").value, 10) || (S.doc ? S.doc.real : 1);
      if (cur > 1) runFitPages(cur - 1);
    };
  }
  if ($("fitplus")) {
    $("fitplus").onclick = () => {
      const cur = parseInt($("fitpages").value, 10) || (S.doc ? S.doc.real : 1);
      if (cur < 100) runFitPages(cur + 1);
    };
  }
  if ($("fitpages")) {
    $("fitpages").onchange = () => runFitPages();
    $("fitpages").onkeydown = e => {
      if (e.key == "Enter") {
        e.preventDefault();
        runFitPages();
      }
    };
  }
  if ($("fitauto")) {
    $("fitauto").onclick = () => {
      fitOverride = null;
      setFitStatus("");
      syncPageCountUI();
      if ($("words").value.trim()) preview();
      else draw();
    };
  }

  const refreshAfterOption = () => {
    remember({ sets: kept });
    S.stale = true;
    mainstep();
    if ($("words").value.trim()) preview();
    else draw();
  };

  if ($("diacritics")) {
    $("diacritics").onchange = e => {
      kept.diacritics = e.target.checked;
      refreshAfterOption();
    };
  }
  if ($("fatigue")) {
    $("fatigue").onchange = e => {
      kept.fatigue = e.target.checked;
      refreshAfterOption();
    };
  }
  if ($("penrules")) {
    $("penrules").onchange = e => {
      kept.pen_rules = e.target.checked;
      syncPenColorsUI();
      refreshAfterOption();
    };
  }
  let pcTimer = 0;
  for (const [role, id] of [["heading", "pc-heading"], ["question", "pc-question"], ["equation", "pc-equation"]]) {
    if ($(id)) {
      const applySwatch = immediate => {
        kept.pen_colors = { ...getPenColors(), [role]: $(id).value };
        remember({ sets: kept });
        S.stale = true;
        mainstep();
        clearTimeout(pcTimer);
        const fire = () => {
          if ($("words").value.trim()) preview();
          else draw();
        };
        if (immediate) fire();
        else pcTimer = setTimeout(fire, 180);
      };
      $(id).oninput = () => applySwatch(false);
      $(id).onchange = () => applySwatch(true);
    }
  }
  if ($("crossok")) $("crossok").onclick = () => confirmCrossPopover();
  if ($("crossno")) $("crossno").onclick = () => closeCrossPopover(true);
  if ($("crossrep")) {
    $("crossrep").onkeydown = e => {
      if (e.key == "Enter") {
        e.preventDefault();
        e.stopPropagation();
        confirmCrossPopover();
      } else if (e.key == "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closeCrossPopover(true);
      }
    };
  }
  if ($("aligneq")) {
    $("aligneq").onclick = () => {
      const w = $("words"), v = w.value;
      const start = v.lastIndexOf("\n", Math.max(0, w.selectionStart) - 1) + 1;
      let end = v.indexOf("\n", w.selectionEnd);
      if (end < 0) end = v.length;
      const block = v.slice(start, end);
      const wrapped = /^\s*\[(?:align|محاذاة)\]\s*\n([\s\S]*?)\n\s*\[\/(?:align|محاذاة)\]\s*$/i.exec(block);
      const next = wrapped ? wrapped[1] : "[align]\n" + block + "\n[/align]";
      w.setRangeText(next, start, end, "select");
      w.focus();
      live();
    };
  }
  $("words").addEventListener("focus", () => S.away = null);
  $("words").oninput = () => { live(); };
  $("words").onkeydown = e => { if (e.key == "Enter" && (e.ctrlKey || e.metaKey)) preview(); };
  $("who").onchange = () => otherhand($("who").value);
  $("newdoc").onclick = async () => { await saveNow(); writing(S.hand, true); $("words").focus(); };
  $("addeq").onclick = () => { const h = $("eq").hidden = !$("eq").hidden; $("addeq").setAttribute("aria-expanded", !h); };
  $("undo").onclick = () => undo();
  $("redo").onclick = () => redo();
  $("again").onclick = () => preview(true);
  $("tips").onclick = () => tips(false);
  $("tipsok").onclick = () => $("tipbox").close();
  $("tipsoff").onchange = e => remember({ notips: SAVED.notips = e.target.checked });
  if ($("pdfquality")) {
    $("pdfquality").value = kept.quality || "print";
    $("pdfquality").onchange = e => { kept.quality = e.target.value; remember({ sets: kept }); };
  }
  $("pdf").onclick = saving(async q => give(await call("pdf", { ...q, quality: ($("pdfquality") && $("pdfquality").value) || kept.quality || "print" }), ".pdf"));
  $("photo").onclick = saving(async q => { for (let i = 0, n = S.doc.real; i < n; i++) give(await call("picture", { ...q, at: i }), (n > 1 ? "-" + (i + 1) : "") + ".jpg"); });

  document.addEventListener("keydown", e => {
    if (S.view != "write" || document.querySelector("dialog[open]") || !$("cover").hidden || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    if (e.key == "Escape") { S.aim = false; select([]); }
    if ((e.ctrlKey || e.metaKey) && e.code == "KeyA" && S.doc && !S.writes) { e.preventDefault(); select(S.doc.words); }
    if ((e.ctrlKey || e.metaKey) && e.code == "KeyZ") { e.preventDefault(); e.shiftKey ? redo() : undo(); }
    if ((e.ctrlKey || e.metaKey) && e.code == "KeyY") { e.preventDefault(); redo(); }
    if (e.key == "Delete" && S.sel.size && !S.writes) { e.preventDefault(); remove(); }
    if (S.sel.size && !S.writes && (e.key == "Enter" || e.key == "Backspace") && (e.target == document.body || e.target.matches(".word"))) {
      e.preventDefault();
      if (e.key == "Enter") shift("down");
      else if (top1(chosen()).up) shift("up");
    }
  });
}
