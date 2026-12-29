// App bootstrap: screen navigation, language switching, activity log, global listeners, and extension hooks.
import { $, el, S, hooks } from "./state.js";
import * as i18n from "./i18n.js";
import * as api from "./api.js";
import * as hands from "./hands.js";
import * as diagram from "./diagram.js";
import * as editor from "./editor.js";
import * as settings from "./settings.js";
import * as splitter from "./splitter.js";
import * as templates from "./templates.js";

const { T, ltr } = i18n;
const { base, call, remember } = api;

// ---- screens
const views = ["home", "add", "reading", "ask", "saved", "write"];

export function go(v) {
  if ($("lost").textContent == S.t.twopages) $("lost").hidden = true;
  if (v != S.view && v == "write") history.pushState(1, "");
  S.view = v;
  views.forEach(x => $(x).hidden = x != v);
  $("steps").hidden = v != "write";
  $("tohome").hidden = v == "home" || !S.state.hands.length;
  $("tryfirst").hidden = $("addlib").hidden = v != "add" || !!S.addTo || !!S.state.hands.length || !hands.libs().length;
  way();
  scrollTo(0, 0);
  if (v == "write") editor.fit();
}

// where the user is while a handwriting is added
export function way() {
  const all = ["add", "reading", "ask", "saved", "write"], at = all.indexOf(S.view);
  $("way").hidden = at < 0 || at > 3;
  $("way").replaceChildren(...all.map((x, i) => {
    const e = el("li", { textContent: S.t["w_" + x], className: i < at ? "done" : i == at ? "now" : "" });
    if (i == at) e.setAttribute("aria-current", "step");
    return e;
  }));
}

export function words() {
  document.documentElement.lang = S.L;
  document.documentElement.dir = S.L == "ar" ? "rtl" : "ltr";
  S.t = T[S.L];
  const t = S.t;
  document.querySelectorAll("[data-t]").forEach(e => e.textContent = t[e.dataset.t]);
  document.querySelectorAll("[data-label]").forEach(e => { e.ariaLabel = t[e.dataset.label]; if (e.tagName == "BUTTON") e.title = e.ariaLabel; });
  document.querySelectorAll("[data-p]").forEach(e => e.placeholder = t[e.dataset.p]);
  for (const b of $("lang").children) b.setAttribute("aria-pressed", b.value == S.L);
  if (S.view == "home") hands.home();
  if (S.view == "add") {
    $("goodphoto").replaceChildren(...t.goodphoto.split("|").map(x => el("li", { textContent: x })));
    $("photoerr").textContent = "";
    hands.addtitle();
    hands.library();
  }
  way();
  editor.sets();
  editor.whose();
  if (S.view == "ask") hands.ask();
  if (S.view == "saved") hands.lack();
  editor.eqkeys();
  if (S.view == "write") { editor.inks(); editor.bar(); }
  if (S.view == "reading") hands.poll();
  settings.refreshLabels();
  splitter.refreshLabels();
  templates.refreshLabels();
  shownow();
}

export async function start() {
  S.state = await call("state");
  if (!S.state.hands.length) return hands.adding();
  hands.home();
}

// ---- the line at the bottom: what runs now, and why it takes time
export async function tick() {
  clearTimeout(S.clock);
  try {
    S.news = await (await fetch(base + "/log")).json();
  } catch {
    S.news = { ...S.news, now: null };
  }
  shownow();
  S.clock = setTimeout(tick, S.news.now || S.writes ? 300 : S.view == "reading" || !$("log").hidden ? 1500 : 5000);
}

const naming = s => (S.t[(s.agent ? "a_" : "s_") + s.what] || s.what);
const amount = n => n.total > 1 ? " " + ltr(Math.min(n.done + (n.what == "page" ? 1 : 0), n.total) + " / " + n.total) : "";

export function shownow() {
  const t = S.t, n = S.news.now, last = [...S.news.steps].reverse().find(s => s.sec >= 1 || s.agent);
  $("now").textContent = n ? naming(n) + amount(n) + " (" + t.sec(n.sec) + ")" : S.writes ? t.preparing : last ? last.agent ? naming(last) : t.lasttook(naming(last), last.sec) : t.idle;
  $("gauge").style.width = n && n.total ? n.done / n.total * 100 + "%" : 0;
  $("logword").textContent = $("log").hidden ? t.log : t.hidelog;
  if ($("wnow")) {
    $("wnow").textContent = n ? naming(n) + amount(n) : t.preparing;
    $("wwhy").textContent = n && t["y_" + n.what] || "";
    if (n && n.total) $("wbar").value = n.done / n.total;
    else $("wbar").removeAttribute("value");
  }
  if ($("log").hidden) return;
  const row = (s, now) => el("li", {},
    el("time", { textContent: new Date(s.at * 1000).toLocaleTimeString(S.L == "ar" ? "ar-IQ-u-nu-latn" : "en", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) }),
    el("span", { textContent: naming(s) + (now ? amount(s) : s.n > 1 ? " " + ltr("(" + s.n + ")") : "") + (t["y_" + s.what] && (now || s.sec >= 2) ? ". " + t["y_" + s.what] : "") }),
    el("em", { textContent: s.sec != null ? t.sec(s.sec) : "" })
  );
  const rows = S.news.steps.map(s => row(s));
  if (n) rows.push(row({ ...n, at: Date.now() / 1000 - n.sec }, true));
  const B = $("log"), down = B.scrollHeight - B.scrollTop - B.clientHeight < 40 || !B.childNodes.length;
  B.replaceChildren(el("p", { textContent: S.news.agent ? t.agent_on : t.agent_off }), rows.length ? el("ol", {}, ...rows) : el("p", { textContent: t.nolog }));
  if (down) B.scrollTop = B.scrollHeight;
}

// Register cross-module hooks
Object.assign(hooks, {
  go,
  way,
  words,
  start,
  tick,
  shownow,
  // hands
  title: hands.title,
  libs: hands.libs,
  home: hands.home,
  adding: hands.adding,
  reading: hands.reading,
  questions: hands.questions,
  lack: hands.lack,
  // editor
  writing: editor.writing,
  opendoc: editor.opendoc,
  docs: editor.docs,
  preview: editor.preview,
  live: editor.live,
  retype: editor.retype,
  draw: editor.draw,
  bar: editor.bar,
  caret: editor.caret,
  place: editor.place,
  dress: editor.dress,
  select: editor.select,
  letgo: editor.letgo,
  hold: editor.hold,
  saveNow: editor.saveNow,
  saveSoon: editor.saveSoon,
  standing: editor.standing,
  sets: editor.sets,
  whose: editor.whose,
  eqkeys: editor.eqkeys,
  inks: editor.inks,
  chosen: editor.chosen,
  get: editor.get,
  zoom: editor.zoom,
  snap: editor.snap,
  keep: editor.keep,
  change: editor.change,
  remove: editor.remove,
  plain: editor.plain,
  aimed: editor.aimed,
  block: editor.block,
  fit: editor.fit,
  tips: editor.tips,
  // diagram
  drawopen: diagram.drawopen,
  pickpic: diagram.pickpic,
  editpic: diagram.editpic,
  // splitter
  openSplitter: splitter.openSplitter,
  // templates
  openTemplateModal: templates.openTemplateModal,
  getTemplate: templates.getTemplate,
  templateBgUrl: templates.templateBgUrl,
});

// Expose clean extension API for feature modules (settings, splitter, templates, etc.)
window.__unhand = { S, hooks, api, i18n, editor, diagram, hands, settings, splitter, templates };

// Global event listeners
$("lang").onclick = e => {
  const l = e.target.value;
  if (!l || l == S.L) return;
  if ($("name").value == S.t.mename) $("name").value = T[l].mename;
  S.L = l;
  if (S.view == "write" && $("busy").hidden) $("werr").textContent = "";
  remember({ lang: S.L });
  words();
};

addEventListener("popstate", () => {
  if (S.view == "write") {
    document.querySelectorAll("dialog[open]").forEach(d => d.close());
    $("tohome").click();
  }
});

if (S.windows) {
  S.windows.onmessage = e => {
    if (S.view == "write" && e.data.paper == S.paper && e.data.me != S.me) {
      $("lost").textContent = S.t.twopages;
      $("lost").hidden = false;
      if (!e.data.back) S.windows.postMessage({ paper: S.paper, me: S.me, back: true });
    }
  };
}

$("tohome").onclick = async () => { await editor.saveNow(); start(); };
$("showlog").onclick = () => { const h = $("log").hidden = !$("log").hidden; $("showlog").setAttribute("aria-expanded", !h); shownow(); tick(); };
$("help").onclick = () => {
  $("helplist").replaceChildren(...S.t.helplist.map(([a, b]) => el("li", {}, el("b", { textContent: a }), el("span", { textContent: b }))));
  $("helpbox").showModal();
  $("helpbox").scrollTop = 0;
};
$("helpok").onclick = () => $("helpbox").close();
$("helpbox").onclick = e => { if (e.target == $("helpbox")) $("helpbox").close(); };

// ---- the page keeps its size: no zoom with two fingers, the wheel or the keys (Ctrl+0 stays, to undo an old zoom)
addEventListener("wheel", e => { if (e.ctrlKey || e.metaKey) e.preventDefault(); }, { passive: false });
for (const ev of ["gesturestart", "gesturechange"]) addEventListener(ev, e => e.preventDefault(), { passive: false });
addEventListener("touchmove", e => { if (e.touches.length > 1) e.preventDefault(); }, { passive: false });
addEventListener("keydown", e => { if ((e.ctrlKey || e.metaKey) && (["+", "-", "=", "_"].includes(e.key) || ["NumpadAdd", "NumpadSubtract"].includes(e.code))) e.preventDefault(); });

// Initialize modules & bootstrap
hands.initHands();
diagram.initDiagram();
editor.initEditor();
settings.initSettings();
splitter.initSplitter();
templates.initTemplates();
templates.loadTemplates().then(() => { editor.sets(); if (S.view == "write" && !S.doc) editor.draw(); });
setInterval(() => call("alive").catch(() => {}), 20000);
words();
start();
tick();
