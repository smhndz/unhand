// Handwriting management: home library, photo upload, reading poll, letter questions, and missing-sign practice.
import { $, el, S, hooks } from "./state.js";
import { ltr, uiIcon } from "./i18n.js";
import { Bad, base, call, trying } from "./api.js";

export const title = n => S.t["r_" + n] || n;
// the one in the language of the page comes first
export const libs = () => [...S.state.ready || []].sort((a, b) => (S.L == "en") * (b.includes("english") - a.includes("english")) || a.localeCompare(b));

export function picture(look, n, v) {
  const src = base + "/sample?name=" + encodeURIComponent(n) + "&v=" + v, i = new Image();
  i.onload = () => {
    const m = el("i");
    m.style.mask = m.style.webkitMask = `url("${src}") center/contain no-repeat`;
    look.replaceChildren(m);
  };
  i.onerror = () => look.replaceChildren(el("span", { textContent: S.t.nosample }));
  i.src = src;
}

export function library() {
  const t = S.t;
  for (const id of ["homelib", "addlib"]) {
    $(id).hidden = !libs().length || id == "addlib" && S.view != "add";
    $(id).replaceChildren(
      el("h2", { textContent: t.lib }),
      el("p", { textContent: t.libhelp }),
      el("div", {}, ...libs().map(n => {
        const use = async () => {
          await call("borrow", { name: n });
          S.state = await call("state");
          hooks.writing(n, true);
        };
        const look = el("button", { type: "button", className: "look", ariaLabel: title(n), onclick: use });
        picture(look, n, 0);
        return el("div", { className: "hand" },
          look,
          el("div", { className: "foot" },
            el("div", { className: "hand-head" }, el("h2", { textContent: title(n), dir: "auto" })),
            el("div", { className: "hand-primary-row" },
              el("button", { type: "button", className: "b hand-primary", onclick: use },
                uiIcon("write"),
                el("span", { textContent: t.tryit })
              )
            )
          )
        );
      }))
    );
  }
}

export function home() {
  const t = S.t;
  hooks.go("home");
  const actBtn = (ico, label, onclick, extraClass = "", extraProps = {}) =>
    el("button", { type: "button", className: "act-btn" + (extraClass ? " " + extraClass : ""), onclick, ...extraProps },
      uiIcon(ico),
      el("span", { textContent: label })
    );

  $("hands").replaceChildren(...S.state.hands.map(h => {
    const j = h.job && h.job.state;
    const todo = j == "waiting" || j == "reading" ? ["wait", () => reading(h.name)]
      : j == "manual_fallback" ? ["manual_fallback", () => reading(h.name)]
      : j == "error" ? ["failed", () => reading(h.name)]
      : j == "adding" ? ["unfinished", () => adding(h.name)]
      : j == "check" || j == "ready" || h.ask ? ["hasask", () => questions(h.name)]
      : null;
    const look = el("button", { type: "button", className: "look", onclick: () => h.ready ? hooks.writing(h.name, true) : todo && todo[1]() });
    look.setAttribute("aria-label", title(h.name));
    if (h.ready) picture(look, h.name, h.version);

    const head = el("div", { className: "hand-head" }, el("h2", { textContent: title(h.name), dir: "auto" }));
    if (todo) head.append(el("span", { className: "hand-status", textContent: t[todo[0]] }));

    const primaryRow = el("div", { className: "hand-primary-row" });
    if (h.ready) {
      primaryRow.append(
        el("button", { type: "button", className: "b main hand-primary", onclick: () => hooks.writing(h.name, true) },
          uiIcon("write"),
          el("span", { textContent: t.write })
        )
      );
      if (todo) {
        primaryRow.append(
          el("button", { type: "button", className: "b", onclick: todo[1] },
            el("span", { textContent: t.go })
          )
        );
      }
    } else if (todo) {
      primaryRow.append(
        el("button", { type: "button", className: "b main hand-primary", onclick: todo[1] },
          uiIcon("continue", "ico ico-dir"),
          el("span", { textContent: t.go })
        )
      );
    }

    const actions = el("div", { className: "hand-actions" });
    if (h.ready) {
      actions.append(
        actBtn("scissors", t.sp_short, () => hooks.openSplitter(h.name)),
        actBtn("export", t.export_short, () => exportHand(h.name), "", { title: t.export_hand })
      );
    }
    if (!todo && title(h.name) == h.name) {
      actions.append(
        actBtn("photo_add", t.addphotos_btn, () => adding(h.name)),
        actBtn("rename", t.rename_btn, () => rename(h.name))
      );
    }
    actions.append(
      actBtn("trash", t.delhand, () => drophand(h.name), "danger", { ariaLabel: t.delhand + " " + title(h.name) })
    );

    const foot = el("div", { className: "foot" }, head);
    if (primaryRow.childNodes.length) foot.append(primaryRow);
    foot.append(actions);
    return el("div", { className: "hand" }, look, foot);
  }),
    el("button", { type: "button", className: "new", onclick: () => adding() },
      el("span", { className: "new-ico" }, uiIcon("new_sheet", "ico-lg")),
      el("span", { className: "new-title", textContent: t.newhand }),
      el("span", { className: "new-sub", textContent: t.newhand_sub })
    ),
    el("button", { type: "button", className: "new", onclick: () => $("importhandfile") && $("importhandfile").click() },
      el("span", { className: "new-ico" }, uiIcon("import_box", "ico-lg")),
      el("span", { className: "new-title", textContent: t.import_hand }),
      el("span", { className: "new-sub", textContent: t.import_sub })
    )
  );
  hooks.docs();
  library();
}

export async function exportHand(n) {
  try {
    const r = await fetch(base + "/hand-export?name=" + encodeURIComponent(n));
    if (!r.ok) {
      const e = await r.json().catch(() => ({ error: r.status }));
      throw new Bad(e.error || r.status);
    }
    const b = await r.blob();
    const a = el("a", { href: URL.createObjectURL(b), download: n.replace(/\s+/g, "-") + ".unhand" });
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  } catch (e) {
    alert(e.message);
  }
}

export async function drophand(n) {
  if (!confirm(S.t.delhandask(title(n)))) return;
  try {
    await call("hand_drop", { name: n });
    if (S.hand == n) { S.hand = ""; S.doc = null; }
    await hooks.start();
  } catch (e) {
    alert(e.message);
  }
}

export async function rename(n) {
  const to = (prompt(S.t.renameask, n) || "").trim();
  if (!to || to == n) return;
  try {
    await call("rename", { name: n, to });
    await hooks.start();
  } catch (e) {
    alert(e.message);
  }
}

// ---- adding photos
let photos = [], made = "", opening = null;

export function addtitle() {
  const t = S.t;
  $("addtitle").textContent = S.addTo ? t.more(S.addTo) : S.state.hands.length ? t.another : t.first;
}

export function adding(n = "") {
  const t = S.t;
  S.addTo = n;
  made = "";
  photos = [];
  thumbs();
  $("adderr").textContent = $("photoerr").textContent = "";
  $("goodphoto").replaceChildren(...t.goodphoto.split("|").map(x => el("li", { textContent: x })));
  $("mine").checked = false;
  $("name").value = n || S.state.hands.length ? "" : t.mename;
  $("namebox").hidden = !!n;
  $("addback").hidden = !S.state.hands.length;
  hooks.go("add");
  addtitle();
  if (!S.addTo && !S.state.hands.length) library();
}

function thumbs() {
  const t = S.t;
  $("thumbs").replaceChildren(...photos.map((f, i) => {
    const im = el("img", { src: f.url || (f.url = URL.createObjectURL(f)), alt: f.name });
    return el("div", {}, im, el("button", { type: "button", textContent: "✕", ariaLabel: t.cancel + " " + f.name, onclick: () => { photos.splice(i, 1); thumbs(); } }));
  }));
}

// only what can be opened is kept, so that a wrong file is told at once and not after all were sent
const heic = f => /\.hei[cf]$/i.test(f.name) || /hei[cf]/.test(f.type);

async function addphotos(files) {
  const t = S.t;
  const bad = [], small = [], hei = [];
  for (const f of files) {
    if (photos.some(p => p.name == f.name && p.size == f.size && p.lastModified == f.lastModified)) continue;
    const im = new Image();
    im.src = f.url = URL.createObjectURL(f);
    if (heic(f)) hei.push(f.name);
    else if (await im.decode().then(() => true, () => false)) {
      photos.push(f);
      if (Math.max(im.naturalWidth, im.naturalHeight) < 600) small.push(f.name);
    } else bad.push(f.name);
  }
  thumbs();
  $("photoerr").textContent = [[bad, t.badphotos], [hei, t.heicphotos], [small, t.smallphotos]]
    .filter(x => x[0].length)
    .map(([a, b]) => b + a.map(n => "\u2068" + n + "\u2069").join(S.L == "ar" ? "، " : ", "))
    .join("\n");
  if (photos.length && $("adderr").textContent == t.needphoto) $("adderr").textContent = "";
}

// ---- waiting for the letters
let timer = 0, busy = false, shown = "";

export function reading(n) {
  S.hand = n;
  shown = "";
  $("typed").value = "";
  $("typeerr").textContent = "";
  $("typing").open = false;
  hooks.go("reading");
  $("progress").textContent = S.t.p_wait;
  clearTimeout(timer);
  poll(true);
}

export async function poll(first) {
  clearTimeout(timer);
  if (S.view != "reading") return;
  try {
    S.state = await call("state");
  } catch {
    timer = setTimeout(poll, 4000);
    return;
  }
  const t = S.t;
  const h = S.state.hands.find(x => x.name == S.hand), j = h && h.job;
  if (S.view != "reading" || busy) return;
  if (!j || j.state == "check" || j.state == "ready") return questions(S.hand);
  const prefill = j.state == "manual_fallback" ? j.draft_text : j.text;
  if (prefill && !$("typed").value && document.activeElement != $("typed")) $("typed").value = prefill;
  const p = $("progress"), done = j.photos.filter(x => x.done).length;
  p.textContent = j.state == "error" ? t.errtitle + j.error
    : j.state == "manual_fallback" ? t.p_fallback(j.error || "")
    : j.state == "adding" || j.state == "reading" && j.text && !S.state.agent ? t.working
    : j.state == "reading" ? t.p_read(done, j.photos.length)
    : S.state.agent ? t.p_wait : t.p_none;
  p.className = j.state == "error" || j.state == "manual_fallback" ? "err" : "";
  document.querySelector(".pen").style.display = j.state == "error" || j.state == "manual_fallback" ? "none" : "";
  if (j.state == "manual_fallback" && !$("typing").open) $("typing").open = true;
  if (j.state == "waiting" && !S.state.agent && !first && !$("typing").open && !shown) $("typing").open = true;
  const next = j.photos.find(x => !x.done);
  if (next && shown != next.file && $("typing").open) {
    shown = next.file;
    $("nextphoto").src = base + "/nextphoto?name=" + encodeURIComponent(S.hand) + "&v=" + done;
  }
  timer = setTimeout(poll, 2000);
}

// ---- questions about letters
let steps = [], n = 0, k = 1;
const split = s => s.replace(/\s/g, "").match(/لا|لأ|لإ|لآ|./gu) || [];

export async function questions(name) {
  S.hand = name;
  const all = (await call("questions", { name })).cards;
  steps = [];
  n = 0;
  const easy = all.filter(c => !c.unsure).sort((a, b) => a.rtl - b.rtl || (a.text < b.text ? -1 : a.text > b.text ? 1 : 0));
  for (let i = 0; i < easy.length; i += 40) steps.push({ all: easy.slice(i, i + 40), bad: new Set() });
  steps.push(...all.filter(c => c.unsure));
  if (!steps.length) return finish();
  hooks.go("ask");
  ask();
}

function tile(x) {
  const N = "http://www.w3.org/2000/svg", s = document.createElementNS(N, "svg");
  const add = (a, o) => {
    const e = document.createElementNS(N, a);
    for (const q in o) e.setAttribute(q, o[q]);
    s.append(e);
  };
  s.setAttribute("viewBox", `0 0 ${x.w} ${x.h}`);
  add("image", { href: x.img, width: x.w, height: x.h });
  for (const c of x.cuts) add("line", { x1: c, x2: c, y1: 0, y2: x.h, stroke: "#b3261e", "stroke-width": 1.5, "vector-effect": "non-scaling-stroke" });
  return s;
}

function names() {
  const c = steps[n], a = split($("says").value);
  if (c.rtl) a.reverse();
  const e = [c.span[0], ...c.cuts, c.span[1]];
  $("names").replaceChildren(...a.map((x, i) => {
    const s = el("span", { textContent: x, dir: c.rtl ? "rtl" : "ltr" });
    s.style.left = (e[i] + e[i + 1]) / 2 * k + "px";
    return s;
  }));
}

function cuts() {
  const c = steps[n];
  $("stage").querySelectorAll(".cut").forEach(e => e.remove());
  c.cuts.forEach((x, i) => {
    const b = el("button", { className: "cut", ariaLabel: "cut " + (i + 1) });
    b.style.left = x * k + "px";
    const set = v => {
      const e = [c.span[0], ...c.cuts, c.span[1]];
      c.cuts[i] = Math.round(Math.min(e[i + 2] - 2, Math.max(e[i] + 2, v)));
      b.style.left = c.cuts[i] * k + "px";
      names();
    };
    b.onpointerdown = e => {
      b.setPointerCapture(e.pointerId);
      b.onpointermove = m => set((m.clientX - $("stage").getBoundingClientRect().left) / k);
    };
    b.onpointerup = () => b.onpointermove = null;
    b.onkeydown = e => {
      if (e.key == "ArrowLeft") set(c.cuts[i] - 1);
      if (e.key == "ArrowRight") set(c.cuts[i] + 1);
    };
    $("stage").append(b);
  });
  names();
}

export function ask() {
  const t = S.t;
  $("qerr").textContent = "";
  $("back").disabled = !n;
  if (n >= steps.length) return finish();
  const c = steps[n], g = !!c.all;
  $("left").textContent = t.left + (steps.length - n);
  $("many").hidden = !g;
  $("single").hidden = $("skip").hidden = g;
  $("ok").textContent = g ? t.next : t.ok;
  $("qhelp").textContent = g ? t.tap : t.qhelp;
  if (g) {
    $("q").textContent = t.group;
    $("many").replaceChildren(...c.all.map(x => {
      const b = el("button", {}, tile(x), el("span", { textContent: x.text, dir: x.rtl ? "rtl" : "ltr" }));
      b.setAttribute("aria-pressed", c.bad.has(x));
      b.classList.toggle("odd", x.odd);
      b.onclick = () => {
        c.bad.has(x) ? c.bad.delete(x) : c.bad.add(x);
        b.setAttribute("aria-pressed", c.bad.has(x));
      };
      return b;
    }));
    return;
  }
  k = Math.min(240 / c.h, Math.min(innerWidth - 110, 820) / c.w);
  $("q").textContent = c.unsure ? t.odd : (split(c.text).length > 1 ? t.several : t.one) + " «" + (c.rtl ? c.text : ltr(c.text)) + "». " + t.sure;
  $("stage").style.cssText = `width:${c.w * k}px;height:${c.h * k}px`;
  $("stage").replaceChildren(el("img", { src: c.img, alt: "", draggable: false }));
  $("says").value = c.text;
  $("says").dir = c.rtl ? "rtl" : "ltr";
  cuts();
}

function reply(skip) {
  const c = steps[n], text = $("says").value;
  if ($("ok").disabled) return;
  trying("qerr", async () => {
    await call("answer", c.all
      ? { name: S.hand, good: c.all.filter(x => !c.bad.has(x)).map(x => x.id), back: [...c.bad].map(x => x.id) }
      : { name: S.hand, id: c.id, skip, text, cuts: c.cuts });
    if (!c.all) c.text = text;
    n++;
  }, $("ok"), $("skip")).then(() => {
    if (!$("qerr").textContent) ask();
  });
}

async function finish() {
  try {
    await call("finish", { name: S.hand });
    S.state = await call("state");
  } catch (e) {
    return $("qerr").textContent = e.message;
  }
  if (S.back) {
    S.back = false;
    hooks.writing(S.hand);
    return hooks.preview();
  }
  S.need = null;
  S.fresh = true;
  lack();
}

// ---- letters and signs that have no sample yet
let lines = [], off = new Set(["greek", "indic", "diacritics"]), sheetphoto = null;

export async function lack() {
  const t = S.t;
  hooks.go("saved");
  $("lackerr").textContent = "";
  sheetphoto = null;
  $("sheetname").textContent = t.sheetphoto;
  let r;
  try {
    r = await call("practice", S.need ? { name: S.hand, items: S.need } : { name: S.hand });
  } catch (e) {
    return $("lackerr").textContent = e.message;
  }
  const all = Object.keys(r.groups);
  $("lacktitle").textContent = S.need ? t.needof : S.fresh ? t.saved : t.lackof(title(S.hand));
  $("lackhelp").textContent = S.need ? t.needhelp : all.length ? t.lackhelp : t.full;
  const got = r.letters || [], none = !S.need && !got.length;
  $("noletters").hidden = !none;
  $("noletters").querySelector("b").textContent = t.noletters_title;
  $("noletters").querySelector("p").textContent = t.noletters_help;
  if (none && S.fresh) $("lacktitle").textContent = t.lackof(title(S.hand));
  if (!S.need && got.length == 1) $("lackhelp").textContent = t["only_" + got[0]] + " " + $("lackhelp").textContent;
  $("groups").hidden = !!S.need;
  $("practice").hidden = $("addsigns").hidden = !all.length && !S.need;
  $("gowrite").textContent = S.need || !all.length || !S.fresh ? t.startwriting : t.later;
  $("groups").replaceChildren(...all.map(g => {
    const c = el("input", { type: "checkbox", checked: !off.has(g), onchange: () => { c.checked ? off.delete(g) : off.add(g); copy(all); } });
    return el("label", {}, c, el("b", { textContent: t["g_" + g] }), el("bdi", { textContent: r.groups[g].join(" ") }));
  }));
  if (S.need) show(r.lines);
  else if (all.length) copy(all);
}

function show(l) {
  lines = l;
  $("lines").replaceChildren(...l.map(x => el("div", { textContent: x, dir: "auto", className: x.split(" ").every(w => [...w].length == 1) ? "signs" : "" })));
}

async function copy(all) {
  const groups = all.filter(g => !off.has(g));
  if (!groups.length) return show([]);
  trying("lackerr", async () => show((await call("practice", { name: S.hand, groups })).lines));
}

export function initHands() {
  $("tryfirst").onclick = () => $("addlib").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth", block: "center" });
  $("files").onchange = e => { const f = [...e.target.files]; e.target.value = ""; opening = addphotos(f); };
  const drop = document.querySelector(".drop");
  for (const ev of ["dragover", "dragleave", "drop"]) {
    $("add").addEventListener(ev, e => {
      e.preventDefault();
      drop.classList.toggle("on", ev == "dragover");
      if (ev == "drop") opening = addphotos([...e.dataTransfer.files]);
    });
  }
  $("addback").onclick = () => hooks.start();
  $("add").onsubmit = e => {
    e.preventDefault();
    const t = S.t;
    const name = S.addTo || $("name").value.trim().replace(/\s+/g, " ");
    const b = $("add").querySelector(".main");
    trying("adderr", async () => {
      if (!name) throw new Bad(t.needname);
      await opening;
      if (!photos.length) throw new Bad(t.needphoto);
      if (!$("mine").checked) throw new Bad(t.needmine);
      b.textContent = t.uploading;
      try {
        if (!S.addTo && made != name) { await call("new", { name }); made = name; }
        for (const f of photos) await call("photo?name=" + encodeURIComponent(name), 0, f);
        await call("start", { name });
      } finally {
        b.textContent = t.send;
      }
      reading(name);
    }, b);
  };

  $("typing").ontoggle = () => { if ($("typing").open) poll(); };
  $("sendtyped").onclick = async () => {
    const b = $("sendtyped");
    busy = true;
    b.textContent = S.t.working;
    await trying("typeerr", async () => {
      const h = (S.state.hands || []).find(x => x.name == S.hand), j = h && h.job;
      const r = j && j.state == "manual_fallback"
        ? await call("photo-manual-text", { name: S.hand, file: j.failed_file || "", text: $("typed").value })
        : await call("typed", { name: S.hand, text: $("typed").value });
      $("typed").value = "";
      if (r.problems && r.problems.length) $("typeerr").textContent = r.problems.join("\n");
    }, b);
    b.textContent = S.t.read;
    busy = false;
    poll();
  };

  $("says").oninput = () => {
    const c = steps[n], m = split($("says").value).length, [a, b] = c.span;
    if (m && m - 1 != c.cuts.length) c.cuts = Array.from({ length: m - 1 }, (_, i) => Math.round(a + (b - a) * (i + 1) / m));
    cuts();
  };
  $("ok").onclick = () => reply(false);
  $("skip").onclick = () => reply(true);
  $("back").onclick = () => { n--; ask(); };
  $("enough").onclick = () => finish();
  $("says").onkeydown = e => { if (e.key == "Enter") reply(false); };

  $("sheetfile").onchange = e => {
    sheetphoto = e.target.files[0] || sheetphoto;
    e.target.value = "";
    if (sheetphoto) $("sheetname").textContent = sheetphoto.name;
  };
  $("addsigns").onclick = () => trying("lackerr", async () => {
    if (!lines.length) throw new Bad(S.t.nolines);
    if (!sheetphoto) throw new Bad(S.t.needphoto);
    await call("photo?name=" + encodeURIComponent(S.hand), 0, sheetphoto);
    S.back = !!S.need;
    const go2 = call("start", { name: S.hand, lines });
    reading(S.hand);
    await go2.catch(() => {});
    poll();
  }, $("addsigns"));
  $("gowrite").onclick = () => hooks.writing(S.hand);
  $("golack").onclick = () => { S.need = null; S.fresh = false; lack(); };
  $("morephotos").onclick = $("noletters").querySelector("button").onclick = () => adding(S.hand);
  $("opensplitter").onclick = () => hooks.openSplitter(S.hand);
  if ($("importhandfile")) {
    $("importhandfile").onchange = async e => {
      const f = e.target.files[0];
      e.target.value = "";
      if (!f) return;
      try {
        await call("hand-import", 0, f);
        await hooks.start();
      } catch (err) {
        alert(err.message);
      }
    };
  }
}
