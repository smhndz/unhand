// Diagrams: on-page drawing manipulation and the interactive diagram editor modal (#drawd).
import { $, el, svg, ruler, val, S, hooks } from "./state.js";
import { ltr, icon } from "./i18n.js";
import { Bad, call, trying, ready } from "./api.js";

export const PIC = /^[\s\u200e\u200f\u2066-\u2069]*\[(?:drawing|رسم) ?(\d{1,6})\]\s*$/i;
export const ispic = w => w.id[0] == "g";
// a drawing is one word for every shape, line and label: g3.2.5 is thing 5 of the second drawing 3, g3.2.5t are its words
export const picof = w => w.id.split(".").slice(0, 2).join(".");
export const partof = w => w.id.split(".")[2];
export const mates = p => S.doc.words.filter(w => w.id.startsWith(p + "."));

// ---- the parts of a drawing on the page. They change in its data, so that arrows follow and its editor shows the same
export const partname = w => S.t[{ box: "d_box", oval: "d_oval", diamond: "d_diamond", arrow: "k_arrow", line: "k_line", text: "k_text" }[w.kind] || "k_pen"];

// the chosen parts of drawings that are not chosen as a whole
export function partly(ws = hooks.chosen()) {
  const of = new Map(), out = new Set();
  for (const w of ws) if (ispic(w)) of.set(picof(w), [...(of.get(picof(w)) || []), w.id]);
  for (const [p, ids] of of) if (ids.length < mates(p).length) ids.forEach(i => out.add(i));
  return out;
}

// the words of a shape go along with it
export function along(ws, some) {
  const out = new Set(ws);
  for (const w of ws) if (some.has(w.id) && !w.id.endsWith("t")) {
    const q = S.doc.words.find(x => x.id == w.id + "t");
    if (q) out.add(q);
  }
  return [...out];
}

// arrows at a shape that is being moved are pale until it is put down
export function loose(some, on) {
  for (const i of some) {
    const p = i.split(".").slice(0, 2).join("."), u = +i.split(".")[2];
    if (S.doc.pics[p]) {
      for (const l of S.doc.pics[p].data.items) {
        if (l.p && u && (l.a == u || l.b == u)) {
          for (const w of mates(p)) if ([l.u + "", l.u + "t"].includes(partof(w))) w.el.classList.toggle("pale", on);
        }
      }
    }
  }
}

// what is under the mouse: words first, then the nearest line, then the smallest shape around it
const seenink = new Map();
function inkof(w) {
  let k = seenink.get(w.img);
  if (k) return k;
  k = {};
  seenink.set(w.img, k);
  if (seenink.size > 600) seenink.delete(seenink.keys().next().value);
  const i = new Image();
  i.onload = () => {
    const c = document.createElement("canvas"), f = Math.min(1, 400 / Math.max(w.w, w.h));
    c.width = Math.max(1, Math.round(w.w * f));
    c.height = Math.max(1, Math.round(w.h * f));
    const g = c.getContext("2d", { willReadFrequently: true });
    g.drawImage(i, 0, 0, c.width, c.height);
    Object.assign(k, { f, w: c.width, h: c.height, a: g.getImageData(0, 0, c.width, c.height).data });
  };
  i.src = w.img;
  return k;
}

let framed = null;
export const picat2 = (X, Y, more = 0) => {
  if (!S.doc || !$("pages").querySelector(".page")) return null;
  for (const p in S.doc.pics) {
    const bs = mates(p).map(w => w.el.getBoundingClientRect());
    if (bs.length && X >= Math.min(...bs.map(b => b.left)) - more && X <= Math.max(...bs.map(b => b.right)) + more && Y >= Math.min(...bs.map(b => b.top)) - more && Y <= Math.max(...bs.map(b => b.bottom)) + more) return p;
  }
  return null;
};

export function frame2(over) {
  const F = $("frame"), ids = [...new Set(hooks.chosen().filter(ispic).map(picof))], some = partly();
  const p = over && S.doc && S.doc.pics[over] ? over : ids.length == 1 ? ids[0] : null;
  const held = p && ids.includes(p) && !some.size;
  framed = p && S.view == "write" && !S.writes && !S.aim && !S.pulling && !$("pages").classList.contains("free") ? p : null;
  F.hidden = !framed;
  if (!framed) return;
  F.classList.toggle("held", !!held);
  const o = $("pages").getBoundingClientRect(), bs = mates(framed).map(w => w.el.getBoundingClientRect());
  const l = Math.min(...bs.map(b => b.left)) - (held ? 3 : 9), u = Math.min(...bs.map(b => b.top)) - (held ? 3 : 9), m = held ? 3 : 9;
  F.style.left = l - o.left + "px";
  F.style.top = u - o.top + "px";
  F.style.width = Math.max(...bs.map(b => b.right)) + m - l + "px";
  F.style.height = Math.max(...bs.map(b => b.bottom)) + m - u + "px";
}

export function pick(X, Y) {
  if (!S.doc || !$("pages").querySelector(".page")) return null;
  let best = null, rank = 9, far = 1e9;
  const z = hooks.zoom();
  const take = (w, r, d) => { if (r < rank || r == rank && d < far) { best = w; rank = r; far = d; } };
  for (const w of S.doc.words) {
    const b = w.el && w.el.getBoundingClientRect();
    if (!b || X < b.left - 6 || X > b.right + 6 || Y < b.top - 6 || Y > b.bottom + 6) continue;
    const off = Math.hypot(Math.max(b.left - X, X - b.right, 0), Math.max(b.top - Y, Y - b.bottom, 0));
    if (!ispic(w)) { if (!off) take(w, 0, 0); continue; }
    if (w.kind == "text") { if (off < 4) take(w, 0, 1 + off); continue; }
    const k = inkof(w), x = (X - b.left) * z, y = (Y - b.top) * z, W = b.width * z, H = b.height * z;
    if (k.a) {
      const r = Math.ceil(7 * z * k.f), cx = Math.round(x * k.f), cy = Math.round(y * k.f);
      let d = 1e9;
      for (let j = Math.max(0, cy - r); j < Math.min(k.h, cy + r + 1); j++) {
        for (let i = Math.max(0, cx - r); i < Math.min(k.w, cx + r + 1); i++) {
          if (k.a[(j * k.w + i) * 4 + 3] > 40) d = Math.min(d, Math.hypot(i - cx, j - cy));
        }
      }
      if (d <= r) take(w, 1, d);
    } else take(w, 1, 99);
    if (off) continue;
    const u = Math.abs(x / W - .5) * 2, v = Math.abs(y / H - .5) * 2;
    if (w.kind == "box" || w.kind == "oval" && u * u + v * v < 1 || w.kind == "diamond" && u + v < 1 || w.kind == "pen" && Math.max(b.width, b.height) < 150) take(w, 2, W * H);
  }
  return best;
}

let hot = null, hotat = 0;
let edits = Promise.resolve();
const alias = new Map();

// change(items) edits a copy of the data. words: shapes grow with their words. fix: what the page did to the parts meanwhile is to be forgotten
export const redraw = (...a) => edits = edits.catch(() => {}).then(() => trying("werr", () => redraw1(...a)));

async function redraw1(p, change, { words, fix } = {}) {
  while (S.drawing || S.previewing) await (S.drawing || S.previewing);
  while (S.doc && !S.doc.pics[p] && alias.has(p)) p = alias.get(p);
  if (!S.doc || S.writes || !S.doc.pics[p] || $("words").value != S.doc.text) return;
  const D = S.D;
  const pic = S.doc.pics[p], d = pic.data, z = S.doc.sizes[p] || 1;
  D.items = JSON.parse(JSON.stringify(d.items));
  D.els = new Map();
  D.shown = new Map();
  D.size = S.doc.size * z / pic.k;
  D.wide = d.wide;
  relink();
  change(D.items);
  follow3(true);
  const items = full();
  if (!items.length) return dropline(p);
  if (words) {
    const r = await call("drawing_show", { ...asking(), data: { ...d, items }, have: [-1] });
    for (const x of r.parts) if (words.includes(parseInt(x.id))) grownup(x);
    follow3(true);
  }
  const f = [...pic.frame], b = union(items);
  f[3] = Math.min(Math.max(f[3], b[3]), Math.max(f[3], f[1] + pic.room));
  const { id } = await call("drawing_put", { doc: S.paper, data: { ...d, items, frame: f } });
  if (!S.doc || $("words").value != S.doc.text) return;
  return swapped(p, id, fix);
}

// the text gets the number of the changed drawing
export async function swapped(p, id, fix) {
  const v = S.doc.text, l = picline(v, p);
  if (!l) return;
  const [n, k] = p.slice(1).split(".").map(Number), now = "g" + id + ".1", moved = { [now]: p };
  for (let j = k + 1; S.doc.pics[`g${n}.${j}`]; j++) moved[`g${n}.${j - 1}`] = `g${n}.${j}`;
  const text = v.slice(0, l[0]) + v.slice(...l).replace(/\d+/, id) + v.slice(l[1]);
  alias.set(p, now);
  alias.delete(now);
  S.wanted = { text, moved, fix };
  $("words").value = text;
  S.stale = true;
  await hooks.retype(true);
  hooks.saveSoon();
  hooks.bar();
  hooks.caret();
  return now;
}

function dropline(p) {
  hooks.select(mates(p));
  hooks.remove();
}

const itemsof = (items, part) => part[0] == "g" ? items.filter(i => i.g == part.slice(1)) : items.filter(i => i.u == parseInt(part));

// parts were moved on the page: was tells where they stood before
export async function dropped(was) {
  const of = new Map();
  for (const [i, c] of was) {
    const w = S.doc.words.find(x => x.id == i);
    if (!w || !ispic(w)) continue;
    const now = hooks.get(i), p = picof(w);
    if (!of.has(p)) of.set(p, []);
    const dx = Math.min(Math.max(now.dx - c.dx, 8 - w.x - c.dx), S.doc.W - 8 - w.x - w.w - c.dx);
    const dy = Math.min(Math.max(now.dy - c.dy, 8 - w.y - c.dy), S.doc.H - 8 - w.y - w.h - c.dy);
    of.get(p).push([partof(w), dx, dy]);
  }
  for (const [p, list] of of) {
    await redraw(p, items => {
      const k = (S.doc.pics[p] || S.doc.pics[alias.get(p)]).k, all = new Set(list.map(l => l[0]));
      for (const [part, dx, dy] of list) {
        if (part.endsWith("t") && all.has(part.slice(0, -1))) continue;
        moveparts(items, part, dx / k, dy / k);
      }
    }, { fix: was });
  }
}

function moveparts(items, part, dx, dy) {
  for (const i of itemsof(items, part)) {
    if (part.endsWith("t") && i.k != "text") i.to = [(i.to ? i.to[0] : 0) + dx, (i.to ? i.to[1] : 0) + dy];
    else if (i.p) { delete i.a; delete i.b; i.p = i.p.map(q => [q[0] + dx, q[1] + dy]); }
    else { i.x += dx; i.y += dy; }
  }
}

let nudged = null;
export function nudge(dx, dy, more) {
  const some = partly();
  if (!some.size) {
    if (!more) hooks.keep();
    return hooks.change(hooks.chosen(), c => ({ ...c, dx: c.dx + dx, dy: c.dy + dy }));
  }
  const ws = along(hooks.chosen(), some);
  if (!nudged) {
    hooks.snap(null);
    nudged = new Map(ws.map(w => [w.id, hooks.get(w.id)]));
  }
  hooks.change(ws, c => ({ ...c, dx: c.dx + dx, dy: c.dy + dy }));
  clearTimeout(nudge.t);
  nudge.t = setTimeout(() => { const was = nudged; nudged = null; dropped(was); }, 450);
}

export async function resized(f) {
  const some = partly();
  if (!some.size || Math.abs(f - 1) < .02) return;
  hooks.snap(null);
  const ws = hooks.chosen().filter(w => some.has(w.id)), of = new Map();
  for (const w of ws) of.set(picof(w), [...(of.get(picof(w)) || []), w]);
  const one = inshape(ws);
  for (const [p, list] of of) {
    const { k, x, y, frame } = S.doc.pics[p];
    const at = w => [(w.x - x) / k + frame[0], (w.y - y) / k + frame[1]];
    const X = Math.min(...list.map(w => at(w)[0])), Y = Math.min(...list.map(w => at(w)[1]));
    const has = new Set(list.map(partof)), mid = list.map(w => [partof(w), at(w)[0] + w.w / k / 2, at(w)[1] + w.h / k / 2]);
    await redraw(p, items => {
      for (const [part, cx, cy] of mid) {
        for (const i of itemsof(items, part)) {
          if (part.endsWith("t")) {
            if (has.has(part.slice(0, -1))) continue;
            i.ts = Math.min(6, Math.max(.3, (i.ts || 1) * f));
            if (!one) moveparts(items, part, (cx - X) * (f - 1), (cy - Y) * (f - 1));
          } else if (i.p) {
            if (i.a == null && i.b == null) i.p = i.p.map(q => [X + (q[0] - X) * f, Y + (q[1] - Y) * f]);
          } else {
            i.x = X + (i.x - X) * f;
            i.y = Y + (i.y - Y) * f;
            i.w *= f;
            i.h *= f;
          }
        }
      }
    }, { words: f > 1 ? [...has].filter(q => q.endsWith("t")).map(q => parseInt(q)) : null });
  }
}

// one label alone keeps its middle, whatever its size
export const inshape = ws => ws.length == 1 && ispic(ws[0]) && ws[0].id.endsWith("t");

export async function removeparts(some) {
  hooks.snap(null);
  const of = new Map();
  for (const i of some) {
    const p = i.split(".").slice(0, 2).join(".");
    of.set(p, [...(of.get(p) || []), i.split(".")[2]]);
  }
  hooks.select([]);
  for (const [p, parts] of of) {
    await redraw(p, items => {
      for (const part of parts) {
        for (const i of itemsof(items, part)) {
          if (part.endsWith("t") && i.k != "text") { i.t = ""; delete i.to; delete i.ts; }
          else take([i]);
        }
      }
    });
  }
}

// the words of the chosen part, in a field beside it
let sayid = null;
export function saying(p) {
  const w = p.length == 1 && ispic(p[0]) ? p[0] : null;
  const i = w && itemsof(S.doc.pics[picof(w)].data.items, partof(w))[0];
  const can = !!i && i.k != "pen" && i.k != "line" && i.g == null;
  $("saybox").hidden = !can;
  if (!can || document.activeElement == $("say")) return;
  $("say").value = i.t || "";
  $("say").placeholder = S.t.typehere;
  sayid = { p: picof(w), u: i.u, fresh: true };
}

function said2() {
  clearTimeout(said2.t);
  said2.t = 0;
  const at = sayid, text = $("say").value;
  if (!at) return;
  if (at.fresh) { at.fresh = false; hooks.snap(null); }
  redraw(at.p, items => {
    const i = items.find(x => x.u == at.u);
    if (!i) return;
    if (i.k == "text" && !text.trim()) return;
    i.t = text;
  }, { words: [at.u] });
}

export function picline(v, id) {
  const [n, k] = id.slice(1).split(".");
  let m = 0, a = 0;
  for (const l of v.split("\n")) {
    const q = PIC.exec(l);
    if (q && +q[1] == n && ++m == k) return [a, a + l.length];
    a += l.length + 1;
  }
  return null;
}

export async function editpic(p) {
  await edits;
  while (S.doc && !S.doc.pics[p] && alias.has(p)) p = alias.get(p);
  if (!S.doc || !S.doc.pics[p]) return;
  hooks.letgo();
  const tint = {};
  for (const w of mates(p)) if (hooks.get(w.id).c) tint[partof(w)] = hooks.get(w.id).c;
  drawopen(S.doc.pics[p].data, null, p, tint);
}

let picat = null;
export function pickpic(at) {
  picat = at;
  $("picfile").click();
}

// ---- drawing: ready diagrams to fill in, shapes joined by arrows, and free lines, on a sheet as in drawing.py. The program draws
// them with the pen. A shape has a number u; an arrow between two shapes knows them as a and b and follows them
const FORM = new Set(["box", "oval", "diamond"]);
const snapd = () => JSON.stringify(S.D.items);
const isform = i => FORM.has(i.k);
const byu = u => u == null ? null : S.D.items.find(i => i.u == u);
const links = i => S.D.items.filter(l => l.p && i.u != null && (l.a == i.u || l.b == i.u));
const newu = () => S.D.items.reduce((m, i) => Math.max(m, i.u || 0), 0) + 1;
// the height of the writing on this sheet
const letters = () => {
  if (S.D.size) return S.D.size * 2;
  const P = hooks.plain();
  return 2 * P.gap * (val("paper") == "grid" && !val("big") ? .54 : .27) / (P.W * .828 * S.D.wide) * 1000;
};
const long = t => ruler.measureText(t || "").width / 20;

function bounds(i) {
  if (i.p) {
    const x = i.p.map(p => p[0]), y = i.p.map(p => p[1]);
    return [x.reduce((a, b) => Math.min(a, b)), y.reduce((a, b) => Math.min(a, b)), x.reduce((a, b) => Math.max(a, b)), y.reduce((a, b) => Math.max(a, b))];
  }
  if (i.w) return [i.x, i.y, i.x + i.w, i.y + i.h];
  const s = letters(), w = Math.max(s * 3, long(i.t) * s);
  return [i.x - w / 2, i.y - s * .7, i.x + w / 2, i.y + s * .7];
}

const kin = i => i.g == null ? [i] : S.D.items.filter(q => q.g == i.g);
const union = l => l.map(bounds).reduce((a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]);

// where the words of an arrow stand: beside its longest part
function beside(l) {
  let m = null, far = -1;
  l.p.slice(1).forEach((b, n) => {
    const a = l.p[n], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
    if (d > far) { far = d; m = [a, b]; }
  });
  const [a, b] = m, s = letters(), w = Math.max(s * 2, long(l.t) * s);
  const d = Math.max(1, far) * (b[0] - a[0] < 0 || b[0] == a[0] && b[1] < a[1] ? -1 : 1);
  const nx = Math.abs((b[1] - a[1]) / d), ny = -Math.abs((b[0] - a[0]) / d);
  return [(a[0] + b[0]) / 2 + nx * (w / 2 + s * .35), (a[1] + b[1]) / 2 + ny * s * .9, w];
}

function outline(i) {
  if (i.k == "box") return `M${i.x} ${i.y}h${i.w}v${i.h}h${-i.w}z`;
  if (i.k == "diamond") return `M${i.x + i.w / 2} ${i.y}L${i.x + i.w} ${i.y + i.h / 2}L${i.x + i.w / 2} ${i.y + i.h}L${i.x} ${i.y + i.h / 2}z`;
  if (i.k == "oval") return `M${i.x} ${i.y + i.h / 2}a${i.w / 2} ${i.h / 2} 0 1 1 ${i.w} 0a${i.w / 2} ${i.h / 2} 0 1 1 ${-i.w} 0z`;
  let d = "M" + i.p.map(p => p.join(" ")).join("L");
  if (i.k == "arrow") {
    const [a, b] = i.p.slice(-2), r = Math.atan2(a[1] - b[1], a[0] - b[0]), n = Math.min(letters() * .62, Math.hypot(a[0] - b[0], a[1] - b[1]) * .45);
    for (const s of [-.5, .5]) d += `M${b[0] + n * Math.cos(r + s)} ${b[1] + n * Math.sin(r + s)}L${b[0]} ${b[1]}`;
  }
  return d;
}

const ROOM = { box: .9, oval: .74, diamond: .6 };

// where words are written: middle, width, height, size of the letters
function wordsat(i) {
  const s = letters();
  if (i.p) { const [x, y, w] = beside(i); return [x, y, w + s, s * 1.4, s]; }
  const b = bounds(i), x = (b[0] + b[2]) / 2, y = (b[1] + b[3]) / 2;
  if (!isform(i)) return [x, y, b[2] - b[0] + s, b[3] - b[1], i.w ? Math.min(s * 2, b[3] - b[1]) : s];
  return [x, y, i.w * ROOM[i.k], i.h * ROOM[i.k], s];
}

// the pictures of the parts come from the program, as they will be on the page. Until one is there, or while its shape changes, a plain line stands in
const form = i => i.p ? JSON.stringify(i.p.map(q => [Math.round(q[0] - i.p[0][0]), Math.round(q[1] - i.p[0][1])])) : isform(i) ? [i.k, Math.round(i.w), Math.round(i.h)] + "" : "";
const corner = i => i.p ? i.p[0] : [i.x, i.y];

function shot3(i, q, x, y, w, h, cls) {
  const e = el("div", { className: "inked" });
  e.style.cssText = `mask:url("${q.img}") 0 0/100% 100%;-webkit-mask:url("${q.img}") 0 0/100% 100%;background:${S.D.tint[q.id] || "var(--pen)"}`;
  const f = svg("foreignObject", { class: cls, x, y, width: Math.max(.1, w), height: Math.max(.1, h) });
  f.append(e);
  return f;
}

function figure(i) {
  const D = S.D;
  let g = D.els.get(i);
  if (!g) { g = svg("g", { class: "item" }); g.item = i; D.els.set(i, g); }
  g.removeAttribute("transform");
  g.replaceChildren();
  const s = letters(), thick = Math.max(1.5, s * .06), at = corner(i);
  const first = i.g == null || D.items.find(q => q.g == i.g) == i;
  const ink = D.shown.get(i.g == null ? i.u + "" : "g" + i.g);
  const fresh = ink && (i.g != null || ink.form == form(i));
  if (i.k != "text") {
    const d = outline(i);
    if (isform(i)) g.append(svg("path", { class: "body", d }));
    else if (i.g != null && first) {
      const b = union(D.items.filter(q => q.g == i.g));
      if (Math.max(b[2] - b[0], b[3] - b[1]) < 170) g.append(svg("rect", { class: "body", x: b[0], y: b[1], width: b[2] - b[0], height: b[3] - b[1] }));
    }
    g.append(svg("path", { class: "hit", d }));
    if (!fresh) g.append(svg("path", { class: "ink", d, "stroke-width": thick }));
    else if (first) g.append(shot3(i, ink, ink.x + at[0] - ink.at[0], ink.y + at[1] - ink.at[1], ink.w, ink.h, "pic"));
  }
  const q = (i.t || "").trim() ? D.shown.get(i.u + "t") : null, [x, y, w, h, z] = wordsat(i);
  if (q && (q.text == i.t || D.edit == i)) {
    const c = q.form == form(i) ? [q.x + at[0] - q.at[0], q.y + at[1] - q.at[1]] : [x - q.w / 2, y - q.h / 2];
    q.now = c;
    g.append(svg("rect", { class: "body", x: c[0], y: c[1], width: q.w, height: q.h }), shot3(i, q, c[0], c[1], q.w, q.h, "pic"));
  } else {
    if (i.k == "text" || i.t) g.append(svg("rect", { class: "body", x: x - w / 2, y: y - h / 2, width: w, height: h }));
    if (!(i.t || "").trim() && D.edit != i && (isform(i) && (!traced() || D.sel.has(i) && i.w > 70) || i.k == "text")) {
      const o = el("div", { textContent: S.t.typehere, dir: "auto", className: "none" });
      o.style.fontSize = z + "px";
      const f = svg("foreignObject", { class: "says", x: x - w / 2, y: y - h / 2, width: w, height: h });
      f.append(o);
      g.append(f);
    }
  }
  return g;
}

// ask for the pictures. Changes that come meanwhile go together after that
const asking = () => ({ name: S.hand, page: val("page"), paper: val("paper"), spacing: val("big") * (val("paper") == "grid" ? .55 : 1), look: val("look"), press: val("press") });
let showing = null;

function show3() {
  const D = S.D;
  D.stale = true;
  if (!showing) showing = (async () => {
    while (D.stale && ($("drawd").open || D.opening)) {
      D.stale = false;
      const items = full(), mine = D.life;
      if (!items.length) break;
      const about = new Map(items.map(i => [i.u, { form: form(i), at: [...corner(i)], text: i.t }]));
      const had = new Map([...D.shown.values()].map(q => [q.n, q.img]));
      let r;
      try {
        r = await call("drawing_show", { ...asking(), data: { wide: D.wide, s: D.s, items: items.map(bare) }, have: [...had.keys()] });
      } catch (e) {
        $("drawerr").textContent = e.message;
        break;
      }
      if (mine != D.life) break;
      D.size = r.size;
      const shown = new Map();
      let grew = false;
      for (const q of r.parts) {
        const i = D.items.find(x => q.id[0] == "g" ? x.g == q.id.slice(1) : x.u == parseInt(q.id));
        if (!i) continue;
        Object.assign(q, about.get(i.u), { img: q.img || had.get(q.n) });
        shown.set(q.id, q);
        if (q.need && (i.typed || D.grow) && q.text == i.t && q.form == form(i)) grew = grownup(q) || grew;
      }
      await Promise.all(r.parts.filter(q => !had.has(q.n)).map(q => ready(q.img)));
      if (mine != D.life) break;
      D.shown = shown;
      if (!grew) D.grow = false;
      else { follow3(true); D.stale = true; }
      $("drawlost").textContent = r.lost.length ? S.t.nosign2(ltr(r.lost.join("  "))) : "";
      for (const i of D.items) figure(i);
      if (!D.drag) { sheetsize(); frame(); }
      placetext();
    }
  })().finally(() => { showing = null; if (D.stale && $("drawd").open) show3(); });
  return showing;
}

const bare = ({ pic, auto, typed, ...i }) => i;
// a drawing that was read from a picture. Its shapes keep their places, and words are fitted into them
const traced = () => S.D.items.some(i => i.g != null);

// a shape grows with its words, and what is below makes room
function grownup(q) {
  const D = S.D;
  const i = q.need && D.items.find(x => x.u == parseInt(q.id));
  if (!i || traced() && !(i.ts > 1)) return false;
  let did = false;
  const w = Math.min(640, q.need[0]);
  if (w > i.w + 1 && w > q.need[0] - 1 && q.need[0] > i.w) { i.x -= (w - i.w) / 2; i.w = w; did = true; }
  if (q.need[1] > i.h + 1 && traced()) { i.y -= (q.need[1] - i.h) / 2; i.h = q.need[1]; return true; }
  if (q.need[1] > i.h + 1) {
    const low = i.y + i.h, more = q.need[1] - i.h;
    i.h = q.need[1];
    for (const x of D.items) if (x != i) {
      if (x.p) { if (x.a == null && x.b == null && Math.min(...x.p.map(p => p[1])) >= low - 2) x.p = x.p.map(p => [p[0], p[1] + more]); }
      else if (x.y >= low - 2) x.y += more;
    }
    did = true;
  }
  return did;
}

// ---- arrows between shapes
const over = (a, b, q) => {
  for (let k = 1; k < 24; k++) {
    const x = a[0] + (b[0] - a[0]) * k / 24, y = a[1] + (b[1] - a[1]) * k / 24;
    if (x > q.x - 6 && x < q.x + q.w + 6 && y > q.y - 6 && y < q.y + q.h + 6) return true;
  }
  return false;
};

function route(l) {
  const D = S.D;
  const A = byu(l.a), B = byu(l.b), mid = i => [i.x + i.w / 2, i.y + i.h / 2];
  const side = (i, q) => {
    const [x, y] = mid(i), dx = (q[0] - x) / i.w, dy = (q[1] - y) / i.h;
    return Math.abs(dy) >= Math.abs(dx) ? [x, dy > 0 ? i.y + i.h : i.y] : [dx > 0 ? i.x + i.w : i.x, y];
  };
  if (!A || !B) {
    if (A) l.p[0] = side(A, l.p[1]);
    if (B) l.p[l.p.length - 1] = side(B, l.p[l.p.length - 2]);
    return;
  }
  const [ax, ay] = mid(A), [bx, by] = mid(B);
  const gx = Math.max(B.x - A.x - A.w, A.x - B.x - B.w), gy = Math.max(B.y - A.y - A.h, A.y - B.y - B.h);
  const down = gy >= gx, two = D.items.some(o => o != l && o.p && o.a == l.b && o.b == l.a) ? (l.a < l.b ? -1 : 1) * 18 : 0;
  l.p = down
    ? [[ax + two, by > ay ? A.y + A.h : A.y], [bx + two, by > ay ? B.y : B.y + B.h]]
    : [[bx > ax ? A.x + A.w : A.x, ay + two], [bx > ax ? B.x : B.x + B.w, by + two]];
  // nearly in line: a straight arrow
  const n = down ? 0 : 1, m = down ? [ax, bx] : [ay, by], r = (down ? Math.min(A.w, B.w) : Math.min(A.h, B.h)) * .35;
  if (Math.abs(m[0] - m[1]) < r) { if (A.k == "box") l.p[0][n] = l.p[1][n]; else if (B.k == "box") l.p[1][n] = l.p[0][n]; }
  const rest = D.items.filter(i => isform(i) && i != A && i != B);
  if (!rest.some(i => over(l.p[0], l.p[1], i))) return;
  // another shape is in the way: go around it
  if (down) {
    const between = rest.filter(i => i.y < Math.max(ay, by) && i.y + i.h > Math.min(ay, by));
    const x0 = Math.min(A.x, B.x, ...between.map(i => i.x)) - 50, x1 = Math.max(A.x + A.w, B.x + B.w, ...between.map(i => i.x + i.w)) + 50;
    const left = ax - x0 <= x1 - ax, x = left ? x0 : x1;
    l.p = [[left ? A.x : A.x + A.w, ay], [x, ay], [x, by], [left ? B.x : B.x + B.w, by]];
  } else {
    const between = rest.filter(i => i.x < Math.max(ax, bx) && i.x + i.w > Math.min(ax, bx));
    const y = Math.max(A.y + A.h, B.y + B.h, ...between.map(i => i.y + i.h)) + 45;
    l.p = [[ax, A.y + A.h], [ax, y], [bx, y], [bx, B.y + B.h]];
  }
}

const follow3 = quiet => { for (const l of S.D.items) if (l.p && (l.a != null || l.b != null)) { route(l); if (!quiet) figure(l); } };

// a saved drawing says only where its arrows end: find the shapes they touch
function relink() {
  const D = S.D;
  let u = newu();
  for (const i of D.items) if (isform(i) && i.u == null) i.u = u++;
  const at = p => (D.items.find(i => isform(i) && p[0] >= i.x - 8 && p[0] <= i.x + i.w + 8 && p[1] >= i.y - 8 && p[1] <= i.y + i.h + 8) || {}).u;
  for (const l of D.items) if ((l.k == "arrow" || l.k == "line") && l.a == null && l.b == null) {
    const a = at(l.p[0]), b = at(l.p[l.p.length - 1]);
    if (a != null) l.a = a;
    if (b != null && b != a) l.b = b;
  }
}

function join2(a, b, text) {
  const D = S.D;
  if (a == b || D.items.some(l => l.a == a.u && l.b == b.u)) return null;
  const l = { k: "arrow", a: a.u, b: b.u, p: [[0, 0], [1, 1]] };
  if (text) l.t = text;
  D.items.push(l);
  route(l);
  return l;
}

// ---- ready diagrams
const shape3 = (k, x, y, u, w = 230, h = 90) => ({ k, x: x - w / 2, y: y - h / 2, w, h, t: "", u });
const tie = (a, b, q) => ({ k: "arrow", a, b, p: [[0, 0], [1, 1]], ...q ? { t: S.t[q] } : {} });
const READY = {
  steps: () => [shape3("oval", 500, 75, 1), shape3("box", 500, 235, 2), shape3("oval", 500, 395, 3), tie(1, 2), tie(2, 3)],
  across: () => { const X = S.L == "ar" ? [850, 500, 150] : [150, 500, 850]; return [shape3("box", X[0], 200, 1), shape3("box", X[1], 200, 2), shape3("box", X[2], 200, 3), tie(1, 2), tie(2, 3)]; },
  choice: () => [shape3("oval", 380, 60, 1, 210, 80), shape3("diamond", 380, 235, 2, 280, 150), shape3("box", 380, 430, 3), shape3("box", 780, 235, 4), tie(1, 2), tie(2, 3, "yes"), tie(2, 4, "no")],
  tree: () => [shape3("box", 500, 75, 1), ...(S.L == "ar" ? [830, 500, 170] : [170, 500, 830]).map((x, n) => shape3("box", x, 290, n + 2)), tie(1, 2), tie(1, 3), tie(1, 4)],
  cycle: () => [shape3("oval", 500, 75, 1), shape3("oval", 800, 265, 2), shape3("oval", 500, 455, 3), shape3("oval", 200, 265, 4), tie(1, 2), tie(2, 3), tie(3, 4), tie(4, 1)],
};

function choices() {
  const D = S.D, t = S.t;
  $("drawpick").replaceChildren(...[...Object.keys(READY), "free", "photo"].map(k => {
    const s = svg("svg", { viewBox: "-20 0 1040 530", "aria-hidden": "true" });
    if (READY[k]) {
      const kept = [D.items, D.els, D.shown];
      D.items = READY[k]();
      D.els = new Map();
      D.shown = new Map();
      for (const i of D.items) { if (i.p) { route(i); delete i.t; } s.append(svg("path", { d: outline(i) })); }
      [D.items, D.els, D.shown] = kept;
    } else s.append(svg("path", k == "free" ? { d: "M120 330C220 60 330 90 340 250S470 470 560 250S760 90 860 300" } : { d: "M200 80H800V450H200zM200 370L400 220L560 350L660 270L800 380M650 170h2" }));
    return el("button", { type: "button", onclick: () => k == "photo" ? pickpic(D.at) : begin(k) }, s, el("b", { textContent: t["r_" + k] }), el("span", { className: "soft", textContent: t["rh_" + k] }));
  }));
}

function begin(k) {
  const D = S.D;
  D.items = READY[k] ? READY[k]() : [];
  D.past = [];
  D.ahead = [];
  canvas(true);
  follow3();
  paintall();
  D.first = snapd() + D.wide;
  if (READY[k]) edit(D.items[0]);
  else mode("pen");
}

function canvas(on) {
  const D = S.D, t = S.t;
  $("drawpick").hidden = on;
  for (const x of ["drawbar", "drawhint", "drawbox", "drawsize", "drawok"]) $(x).hidden = !on;
  $("drawtitle").textContent = D.old ? t.drawedit : on ? t.drawing : t.drawnew;
}

// ---- what the user sees
const scale = () => ($("drawsvg").clientWidth || 900) / S.D.view[2];

function frame() {
  const D = S.D, t = S.t;
  const Svg = $("drawsvg"), O = $("drawover"), z = 1 / scale();
  Svg.querySelectorAll(".on,.grip").forEach(e => e.remove());
  O.replaceChildren();
  const all = [...D.sel];
  for (const b of all.length > 30 || all.length && all[0].g != null && all.every(q => q.g == all[0].g) ? [union(all)] : all.map(bounds)) {
    Svg.append(svg("rect", { class: "on", x: b[0] - 5, y: b[1] - 5, width: b[2] - b[0] + 10, height: b[3] - b[1] + 10 }));
  }
  if (D.from) Svg.append(svg("path", { class: "on from", d: outline(D.from) }));
  const i = all.length == 1 ? all[0] : null;
  if (!all.length || D.mode || D.drag) return;
  if (i && isform(i)) for (const [x, y] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
    const e = svg("rect", { class: "grip", x: i.x + x * i.w - 6 * z, y: i.y + y * i.h - 6 * z, width: 12 * z, height: 12 * z, style: `cursor:${x == y ? "nwse" : "nesw"}-resize` });
    e.grip = [x, y];
    Svg.append(e);
  }
  const b = union(all);
  const put = (e, x, y) => { e.style.left = (x - D.view[0]) / z + "px"; e.style.top = (y - D.view[1]) / z + "px"; O.append(e); return e; };
  const btn = (c, label, fn, ...k) => el("button", { type: "button", className: c, title: label, ariaLabel: label, onclick: fn }, ...k);
  if (i && isform(i)) for (const [d, x, y] of [["u", i.x + i.w / 2, i.y - 24 * z], ["d", i.x + i.w / 2, i.y + i.h + 24 * z], ["l", i.x - 24 * z, i.y + i.h / 2], ["r", i.x + i.w + 24 * z, i.y + i.h / 2]]) {
    if (!taken(i, d)) put(btn("plus", t.addnext, () => plus(i, d), "+"), x, y);
  }
  const m = el("div", { className: "mini" },
    ...i && isform(i) ? ["box", "oval", "diamond"].map(k => {
      const e = btn("", t["d_" + k], () => { const c = snapd(); i.k = k; figure(i); follow3(); step(c); drawstate(); }, icon(k));
      e.setAttribute("aria-pressed", i.k == k);
      return e;
    }) : [],
    btn("bin", t.remove2, drop2, icon("bin"), el("span", { textContent: t.deldoc }))
  );
  put(m, (b[0] + b[2]) / 2, b[1]);
  const top = (b[1] - D.view[1]) / z - m.offsetHeight - (i && isform(i) && !taken(i, "u") ? 44 : 12), W = Svg.clientWidth;
  m.style.top = (top < 2 ? (b[3] - D.view[1]) / z + (i && isform(i) && !taken(i, "d") ? 44 : 12) : top) + "px";
  if (innerWidth <= 560) m.style.top = Svg.clientHeight + 7 + "px";
  m.style.left = Math.max(2, Math.min(W - m.offsetWidth - 2, (b[0] + b[2] - 2 * D.view[0]) / 2 / z - m.offsetWidth / 2)) + "px";
}

const taken = (i, d) => links(i).some(l => {
  const p = l.a == i.u ? l.p[0] : l.p[l.p.length - 1];
  return d == "u" ? p[1] <= i.y + 1 : d == "d" ? p[1] >= i.y + i.h - 1 : d == "l" ? p[0] <= i.x + 1 : p[0] >= i.x + i.w - 1;
});

function drawstate() {
  const D = S.D, t = S.t;
  for (const b of $("drawtools").children) if (b.dataset.m) b.setAttribute("aria-pressed", b.dataset.m == D.mode);
  $("drawsvg").classList.toggle("put", !!D.mode);
  $("drawundo").disabled = !D.past.length && !D.edit;
  $("drawredo").disabled = !D.ahead.length;
  $("drawwords").hidden = !D.pic || !!D.pic.done;
  $("drawhint").textContent = D.mode == "pen" ? t.h_pen
    : D.mode == "arrow" ? D.from ? t.h_arrow2 : t.h_arrow1
    : D.edit ? D.edit.p ? t.h_label : isform(D.edit) ? t.h_type : t.h_text
    : D.pic ? t.h_pic : t.h_idle;
  frame();
  placetext();
}

function sheetsize() {
  const D = S.D;
  const b = D.items.length ? union(D.items) : [0, 0, 1000, 560], phone = innerWidth <= 560 && D.items.length;
  const mid = (b[0] + b[2]) / 2, x0 = Math.min(phone ? mid - 260 : 0, b[0] - 60), y0 = Math.min(phone ? b[1] : 0, b[1] - (phone ? 80 : 165));
  const x1 = Math.max(phone ? mid + 260 : 1000, b[2] + 60), y1 = Math.max(phone ? 0 : 520, b[3] + (phone ? 80 : 70));
  D.view = [x0, y0, x1 - x0, y1 - y0];
  const Svg = $("drawsvg"), r = D.view[2] / D.view[3];
  Svg.setAttribute("viewBox", D.view.join(" "));
  const A = $("drawarea").style;
  A.width = `min(100%,calc((100vh - 330px)*${r.toFixed(4)}))`;
  A.aspectRatio = r;
}

const big3 = i => isform(i) ? i.w * i.h : 0;

function paintall() {
  const D = S.D;
  D.els = new Map();
  sheetsize();
  const order = [...D.items].sort((a, b) => big3(b) - big3(a));
  $("drawsvg").replaceChildren(...order.map(figure));
  drawstate();
  show3();
}

function step(before) {
  const D = S.D;
  if (before == snapd()) return;
  show3();
  D.past.push(before);
  if (D.past.length > 100) D.past.shift();
  D.ahead = [];
}

function back3(from, to) {
  const D = S.D;
  done2();
  if (!from.length) return;
  to.push(snapd());
  D.items = JSON.parse(from.pop());
  D.sel.clear();
  D.from = null;
  if (D.pic) D.pic.done = !D.items.some(i => i.pic);
  paintall();
}

function mode(m) {
  const D = S.D;
  done2();
  D.mode = m;
  D.from = null;
  D.sel.clear();
  drawstate();
}

// ---- writing in a shape, right where it stands
function edit(i) {
  const D = S.D;
  if (D.edit == i) return $("drawtext").focus();
  done2();
  D.mode = null;
  D.from = null;
  D.edit = i;
  D.was = snapd();
  D.sel = new Set([i]);
  figure(i);
  const T = $("drawtext");
  T.value = i.t || "";
  T.hidden = false;
  T.placeholder = S.t.typehere;
  drawstate();
  T.focus({ preventScroll: true });
  T.select();
}

// the field for typing is invisible once the words are there in the handwriting; the pen stands between their letters
function placetext() {
  const D = S.D;
  const i = D.edit, T = $("drawtext"), C = $("drawcaret"), M = $("drawmarks");
  C.hidden = true;
  M.replaceChildren();
  if (!i) return;
  const [x, y, w, h, s] = wordsat(i), z = scale();
  T.style.fontSize = s * z + "px";
  T.style.width = Math.max(w * z, 70) + "px";
  T.style.height = "0";
  const tall = Math.max(T.scrollHeight, s * z * 1.3, isform(i) ? Math.min(h * z, 900) : 0);
  T.style.height = tall + "px";
  T.style.left = (x - D.view[0]) * z - Math.max(w * z, 70) / 2 + "px";
  T.style.top = (y - D.view[1]) * z - tall / 2 + "px";
  const q = (i.t || "").trim() ? D.shown.get(i.u + "t") : null;
  T.classList.toggle("ghost", !!q);
  T.style.paddingTop = q || !isform(i) ? "0" : Math.max(0, (tall - s * z * 1.25) / 2) + "px";
  if (!q) return;
  const put = (e, l, u, w2, h2) => {
    e.style.left = (q.now[0] + l - D.view[0]) * z + "px";
    e.style.top = (q.now[1] + u - D.view[1]) * z + "px";
    if (w2 != null) e.style.width = w2 * z + "px";
    e.style.height = h2 * z + "px";
  };
  const a = T.selectionStart, b = T.selectionEnd;
  if (a != b) {
    for (const [y2, spans] of q.rows) for (const p of spans) {
      if (p[2] >= b || p[3] <= a) continue;
      let f = share(p, Math.max(a, p[2])), g = share(p, Math.min(b, p[3]));
      if (p[4]) [f, g] = [1 - g, 1 - f];
      const e = el("i");
      put(e, p[0] + f * (p[1] - p[0]), y2 - q.size * 2, (g - f) * (p[1] - p[0]), q.size * 2.8);
      M.append(e);
    }
    return;
  }
  const c = stand3(q, a, i.t);
  C.hidden = false;
  put(C, c[0], c[1] - q.size * 2, null, q.size * 2.8);
  C.style.animation = "none";
  C.offsetWidth;
  C.style.animation = "";
}

const share = (p, i) => i <= p[2] ? 0 : i >= p[3] ? 1 : p[6] && p[6].length == p[3] - p[2] - 1 ? p[6][i - p[2] - 1] : (i - p[2]) / (p[3] - p[2]);

// where place i of the words stands in their picture
function stand3(q, i, text) {
  let best = null, rank = 0, end = -1;
  for (const [y, spans] of q.rows) for (const p of spans) {
    const r = p[2] < i && i <= p[3] ? 3 : i == p[2] ? 2 : p[3] < i && p[3] > end ? 1 : 0;
    if (!r || r < rank) continue;
    rank = r;
    end = p[3];
    const f = share(p, i);
    best = [p[4] ? p[1] - f * (p[1] - p[0]) : p[0] + f * (p[1] - p[0]), y, p];
  }
  if (!best) return [q.w / 2, q.rows.length ? q.rows[0][0] : q.h / 2];
  if (rank == 1) {
    const gap = (text || "").slice(end, i), n = gap.split("\n").length - 1;
    if (n) return [q.w / 2, best[1] + n * 2.7 * q.size];
    best[0] += (best[2][4] ? -1 : 1) * gap.length * q.size * .8;
  }
  return best;
}

function index3(q, x, y) {
  const row = q.rows.reduce((a, b) => Math.abs(b[0] - q.size * .6 - y) < Math.abs(a[0] - q.size * .6 - y) ? b : a);
  const off = p => Math.max(p[0] - x, x - p[1], 0);
  const p = row[1].reduce((a, b) => off(b) < off(a) ? b : a);
  let k = (x - p[0]) / Math.max(1, p[1] - p[0]), at = p[2], far = 9;
  if (p[4]) k = 1 - k;
  for (let i = p[2]; i <= p[3]; i++) {
    const d = Math.abs(share(p, i) - k);
    if (d < far) { far = d; at = i; }
  }
  return at;
}

function done2() {
  const D = S.D;
  const i = D.edit;
  if (!i) return;
  D.edit = null;
  $("drawtext").hidden = true;
  i.t = (i.t || "").trim();
  if (!i.t && (i.auto || i.k == "text")) take([i]);
  else { delete i.auto; figure(i); }
  if (!i.t && i.p) delete i.t;
  step(D.was);
  sheetsize();
  drawstate();
  show3();
}

function take(list) {
  const D = S.D;
  const gone = new Set(list), us = new Set(list.map(i => i.u).filter(u => u != null));
  D.items = D.items.filter(i => !gone.has(i) && !(i.p && (us.has(i.a) || us.has(i.b))));
  for (const [i, g] of D.els) if (!D.items.includes(i)) { g.remove(); D.els.delete(i); D.sel.delete(i); }
}

// Enter: the next empty shape, or a new one after this
function next2() {
  const D = S.D;
  const i = D.edit;
  if (!i) return;
  if (!isform(i)) { done2(); return $("drawsvg").focus(); }
  const n = D.items.indexOf(i), empty = [...D.items.slice(n + 1), ...D.items.slice(0, n)].find(q => isform(q) && !q.t);
  if (!(i.t || "").trim() && i.auto) return done2();
  if (empty) return edit(empty);
  const from = links(i).find(l => l.b == i.u), p = from && from.p.slice(-2);
  const way = p && Math.abs(p[1][0] - p[0][0]) > Math.abs(p[1][1] - p[0][1]) ? p[1][0] > p[0][0] ? "r" : "l" : "d";
  plus(i, way);
}

// + adds a shape on that side, with an arrow to it
function plus(i, d) {
  const D = S.D, t = S.t;
  done2();
  if (!D.items.includes(i)) return;
  const c = snapd(), w = 230, h = 90, side = d == "l" || d == "r", gap = i.k == "diamond" && side ? 110 : 75;
  const n = { k: "box", x: i.x + i.w / 2 - w / 2, y: i.y + i.h / 2 - h / 2, w, h, t: "", u: newu(), auto: 1 };
  if (d == "d") n.y = i.y + i.h + gap;
  if (d == "u") n.y = i.y - h - gap;
  if (d == "r") n.x = i.x + i.w + gap;
  if (d == "l") n.x = i.x - w - gap;
  const x0 = n.x, y0 = n.y;
  const busy = () => D.items.some(q => isform(q) && n.x < q.x + q.w + 20 && n.x + w + 20 > q.x && n.y < q.y + q.h + 20 && n.y + h + 20 > q.y);
  for (let k = 1; busy() && k < 40; k++) {
    const o = (k % 2 ? 1 : -1) * Math.ceil(k / 2);
    if (side) n.y = y0 + o * (h + 40);
    else n.x = x0 + o * (w + 40);
  }
  D.items.push(n);
  const out = links(i).filter(l => l.a == i.u).length;
  join2(i, n, i.k == "diamond" && out < 2 ? [t.yes, t.no][out] : "");
  D.past.push(c);
  D.ahead = [];
  follow3();
  paintall();
  edit(n);
  const q = links(n)[0];
  if (q) figure(q);
}

function addform(k) {
  const D = S.D;
  done2();
  const c = snapd(), low = D.items.length ? union(D.items)[3] + 50 : 60;
  const n = k == "text" ? { k, x: 500, y: low + 20, t: "" } : { k, x: 385, y: low, w: 230, h: k == "diamond" ? 130 : 90, t: "", u: newu() };
  D.items.push(n);
  D.past.push(c);
  D.ahead = [];
  D.mode = null;
  paintall();
  edit(n);
}

function drop2() {
  const D = S.D;
  const l = [...D.sel];
  if (!l.length) return;
  const i = D.edit;
  D.edit = null;
  $("drawtext").hidden = true;
  const b = i ? D.was : snapd();
  take(l);
  D.sel.clear();
  step(b);
  follow3();
  paintall();
  $("drawsvg").focus({ preventScroll: true });
}

export function drawopen(d, at, old, tint) {
  const D = S.D, t = S.t;
  D.at = at;
  D.old = old || null;
  D.tint = tint || {};
  D.life = (D.life || 0) + 1;
  D.shown = new Map();
  D.size = 0;
  D.grow = false;
  D.s = d && d.s || 1 + Math.floor(Math.random() * 999998);
  $("drawlost").textContent = "";
  D.items = (d ? d.items : []).map(i => ({ ...i, ...i.p ? { p: i.p.map(p => [...p]) } : {} }));
  D.wide = d ? d.wide : 1;
  D.past = [];
  D.ahead = [];
  D.sel = new Set();
  D.mode = D.from = D.edit = D.pic = null;
  $("drawtext").hidden = true;
  relink();
  D.first = d ? snapd() + D.wide : "";
  $("drawok").textContent = old ? t.tablesave : t.drawput;
  $("drawerr").textContent = "";
  $("drawbusy").hidden = true;
  const b = (k, label, fn, m) => {
    const e = el("button", { type: "button", onclick: fn }, icon(k), el("span", { textContent: label }));
    if (m) e.dataset.m = m;
    return e;
  };
  const on = m => () => mode(D.mode == m ? null : m);
  $("drawtools").replaceChildren(
    el("span", { textContent: t.d_add }),
    ...["box", "oval", "diamond", "text"].map(k => b(k, t["d_" + k], () => addform(k))),
    b("arrow", t.d_arrow, on("arrow"), "arrow"),
    b("pen", t.d_pen, on("pen"), "pen")
  );
  $("drawsize").replaceChildren(
    el("legend", { textContent: t.drawsize }),
    el("div", {}, ...[[.5, t.small], [.75, t.medium], [1, t.large]].map(([v, a]) =>
      el("label", {}, el("input", {
        type: "radio", name: "drawsize", value: v, checked: Math.abs(D.wide - v) < .13,
        onchange: () => { done2(); D.wide = v; D.grow = true; D.size = 0; follow3(); paintall(); }
      }), a)
    ))
  );
  if (!$("drawd").open) $("drawd").showModal();
  choices();
  canvas(!!d);
  if (d) paintall();
  else $("drawpick").firstChild.focus({ preventScroll: true });
}

const spotof = (e, free) => {
  const D = S.D, r = $("drawsvg").getBoundingClientRect(), k = D.view[2] / r.width;
  return [D.view[0] + (e.clientX - r.left) * k, D.view[1] + (e.clientY - r.top) * k]
    .map((v, n) => free ? v : Math.round(Math.min(D.view[n] + D.view[n + 2], Math.max(D.view[n], v))));
};

const format = p => [...S.D.items].reverse().find(i => isform(i) && p[0] >= i.x - 10 && p[0] <= i.x + i.w + 10 && p[1] >= i.y - 10 && p[1] <= i.y + i.h + 10);

const full = () => {
  const D = S.D;
  let u = newu();
  for (const i of D.items) if (i.u == null) i.u = u++;
  return D.items.filter(i => i.k != "text" || (i.t || "").trim());
};

function leavedraw() {
  const D = S.D;
  done2();
  if (!$("drawbox").hidden && snapd() + D.wide != D.first && full().length && !confirm(S.t.drawdrop)) return;
  closedraw();
}

function closedraw() {
  const D = S.D;
  if (D.job) { D.job.stop = true; D.job = null; }
  D.edit = null;
  $("drawtext").hidden = true;
  $("drawd").close();
}

// a picture becomes strokes. Its printed words can be read by the agent and written by hand instead
function under2(items) {
  const D = S.D;
  const low = D.items.length ? union(D.items)[3] + 40 : 0, u = newu(), g = D.items.reduce((m, i) => Math.max(m, i.g || 0), 0);
  return items.map(i => ({ ...i, pic: 1, u: i.u + u, ...i.g != null ? { g: i.g + g } : {}, ...i.p ? { p: i.p.map(p => [p[0], p[1] + low]) } : { y: i.y + low } }));
}

async function busy2(text, fn) {
  const D = S.D;
  const job = D.job = {};
  $("drawbusy").textContent = text;
  $("drawbusy").hidden = false;
  try {
    return await trying("drawerr", () => fn(job), $("drawok"), $("drawwords"));
  } finally {
    if (D.job == job) { D.job = null; $("drawbusy").hidden = true; drawstate(); }
  }
}

async function tracepic(f) {
  const D = S.D;
  canvas(true);
  D.pic = { done: true };
  D.mode = null;
  sheetsize();
  await busy2(S.t.tracing, async job => {
    const r = await call("trace", 0, f);
    if (job.stop) return;
    const b = snapd();
    D.items.push(...under2(r.data.items));
    D.pic = { key: r.key };
    D.sel.clear();
    step(b);
    paintall();
  });
  if ($("drawd").open && !D.items.length) { D.pic = null; canvas(false); }
}

export function initDiagram() {
  $("allof").onclick = () => { if (framed) { hooks.letgo(); hooks.select(mates(framed)); hooks.caret(); } };
  $("allgrip").onpointerdown = e => { if (!framed || e.button) return; hooks.letgo(); hooks.select(mates(framed)); hooks.caret(); $("grip").onpointerdown(e); };

  $("pages").addEventListener("pointermove", e => {
    if (e.pointerType != "mouse" || e.buttons || hotat || !S.doc) return;
    hotat = requestAnimationFrame(() => {
      hotat = 0;
      const w = S.doc && pick(e.clientX, e.clientY), now = w && ispic(w) ? w.el : null;
      const over = e.target.closest("#frame") ? framed : w && !ispic(w) ? null : picat2(e.clientX, e.clientY, 16);
      if (over != framed) frame2(over);
      if (now != hot) {
        if (hot) hot.classList.remove("hot");
        hot = now;
        if (hot) hot.classList.add("hot");
        $("pages").classList.toggle("onpart", !!hot);
      }
    });
  });

  $("pages").addEventListener("dblclick", e => {
    const w = pick(e.clientX, e.clientY), on = e.target.closest(".word");
    if (!w || !ispic(w)) {
      const p = !w && !on || on && ispic(on.w) ? picat2(e.clientX, e.clientY) : null;
      if (p && !w) { e.stopPropagation(); e.preventDefault(); return editpic(p); }
      if (on && ispic(on.w)) e.stopPropagation();
      return;
    }
    e.stopPropagation();
    e.preventDefault();
    if (S.writes || S.multi) return;
    hooks.select([w]);
    hooks.caret();
    if ($("saybox").hidden) editpic(picof(w));
    else { $("say").focus(); $("say").select(); }
  }, true);

  $("say").oninput = () => { clearTimeout(said2.t); said2.t = setTimeout(said2, 160); };
  $("say").onblur = () => { if (said2.t) said2(); if (sayid) sayid.fresh = true; };
  $("say").onkeydown = e => {
    if ((e.key == "Enter" || e.key == "Escape") && !e.isComposing) {
      e.preventDefault();
      e.stopPropagation();
      $("say").blur();
      const w = hooks.chosen()[0];
      if (w && w.el) w.el.focus({ preventScroll: true });
    }
  };

  $("picfile").onchange = e => {
    const f = e.target.files[0];
    e.target.value = "";
    if (!f) return;
    if (!$("drawd").open) drawopen(null, picat || hooks.aimed());
    tracepic(f);
  };
  $("adddraw").onclick = () => drawopen(null, hooks.aimed());

  // #drawtext pointer & keyboard events
  {
    const T = $("drawtext");
    let from = null;
    const at = e => {
      const i = S.D.edit, q = i && T.classList.contains("ghost") && S.D.shown.get(i.u + "t");
      if (!q || !q.rows.length) return null;
      const [x, y] = spotof(e, true);
      return index3(q, x - q.now[0], y - q.now[1]);
    };
    T.addEventListener("pointerdown", e => {
      const i = at(e);
      if (i == null || e.button) return;
      e.preventDefault();
      T.focus({ preventScroll: true });
      if (e.detail > 1) T.select();
      else { from = i; T.setSelectionRange(i, i); T.setPointerCapture(e.pointerId); }
      placetext();
    });
    T.addEventListener("mousedown", e => { if (T.classList.contains("ghost")) e.preventDefault(); });
    T.addEventListener("dblclick", () => { T.select(); placetext(); });
    T.addEventListener("pointermove", e => {
      if (from == null) return;
      const i = at(e);
      if (i != null) { T.setSelectionRange(Math.min(i, from), Math.max(i, from), i < from ? "backward" : "forward"); placetext(); }
    });
    T.addEventListener("pointerup", () => from = null);
    T.addEventListener("pointercancel", () => from = null);
    document.addEventListener("selectionchange", () => { if (S.D.edit && document.activeElement == T && T.classList.contains("ghost")) placetext(); });
  }

  $("drawtext").oninput = () => {
    const D = S.D, i = D.edit;
    if (!i) return;
    i.t = $("drawtext").value;
    i.typed = 1;
    if (!i.t.trim()) D.shown.delete(i.u + "t");
    figure(i);
    placetext();
    show3();
  };
  $("drawtext").onkeydown = e => {
    if (e.isComposing) return;
    if (e.key == "Enter" && !e.shiftKey) { e.preventDefault(); next2(); }
    else if (e.key == "Tab") { e.preventDefault(); next2(); }
  };
  $("drawtext").onblur = () => setTimeout(() => { if (S.D.edit && document.hasFocus() && $("drawd").open && document.activeElement != $("drawtext")) done2(); });

  $("drawsvg").addEventListener("pointerdown", e => {
    const D = S.D;
    if (e.button || !$("drawbusy").hidden) return;
    e.preventDefault();
    const Svg = $("drawsvg"), hit = (e.target.closest && e.target.closest(".item") || {}).item, grip = e.target.grip;
    const a = spotof(e), add = e.shiftKey || e.ctrlKey || e.metaKey, held = [...D.sel][0];
    done2();
    if (hit && !D.items.includes(hit)) return;
    Svg.focus({ preventScroll: true });
    Svg.setPointerCapture(e.pointerId);
    const before = snapd();
    let move = null, end = null, far = false;
    if (D.mode == "pen") {
      const i = { k: "pen", p: [a] };
      move = p => {
        const l = i.p[i.p.length - 1];
        if (Math.hypot(l[0] - p[0], l[1] - p[1]) >= 3) i.p.push(p);
        if (i.p.length == 2) D.items.push(i);
        if (i.p.length > 1) { const g = figure(i); if (!g.isConnected) Svg.append(g); }
      };
    } else if (D.mode == "arrow") {
      const f = format(a), first = D.from, l = svg("path", { class: "ink hint", "stroke-width": 2 });
      if (!first && f) D.from = f;
      drawstate();
      const from = D.from;
      move = p => { const s = from ? [from.x + from.w / 2, from.y + from.h / 2] : a; l.setAttribute("d", `M${s.join(" ")}L${p.join(" ")}`); Svg.append(l); };
      end = p => {
        l.remove();
        const to = format(p);
        let made = null;
        if (from && to && to != from) made = join2(from, to);
        else if (far && !(from && to == from) && Math.hypot(p[0] - a[0], p[1] - a[1]) > 30) {
          made = { k: "arrow", p: [a, p] };
          if (from) made.a = from.u;
          else if (to) made.b = to.u;
          D.items.push(made);
          route(made);
        }
        if (made || from && to && to != from) {
          D.from = null;
          D.mode = null;
          if (made) { Svg.append(figure(made)); follow3(); D.sel = new Set([made]); }
        } else if (first && !to) D.from = null;
      };
    } else if (grip && held && isform(held)) {
      const i = held, o = { ...i };
      D.sel = new Set([i]);
      D.drag = true;
      move = p => {
        const x0 = grip[0] ? o.x : Math.min(p[0], o.x + o.w - 40), x1 = grip[0] ? Math.max(p[0], o.x + 40) : o.x + o.w;
        const y0 = grip[1] ? o.y : Math.min(p[1], o.y + o.h - 30), y1 = grip[1] ? Math.max(p[1], o.y + 30) : o.y + o.h;
        Object.assign(i, { x: x0, y: y0, w: x1 - x0, h: y1 - y0 });
        delete i.typed;
        figure(i);
        follow3();
        frame();
      };
      end = () => show3();
    } else if (hit) {
      if (add && D.sel.has(hit)) kin(hit).forEach(q => D.sel.delete(q));
      else { if (!add && !D.sel.has(hit)) D.sel.clear(); kin(hit).forEach(q => D.sel.add(q)); }
      drawstate();
      const set = new Set(D.sel), was = [...set].map(i => [i, JSON.parse(JSON.stringify(i))]), others = D.items.filter(i => isform(i) && !set.has(i));
      move = p => {
        D.drag = true;
        let dx = p[0] - a[0], dy = p[1] - a[1];
        if (set.size == 1 && isform(hit)) {
          const o = was[0][1];
          for (const q of others) {
            const x = q.x + q.w / 2 - o.x - o.w / 2, y = q.y + q.h / 2 - o.y - o.h / 2;
            if (Math.abs(x - dx) < 9) dx = x;
            if (Math.abs(y - dy) < 9) dy = y;
          }
        }
        for (const [i, o] of was) {
          if (o.p) {
            if (o.a != null || o.b != null) { if (set.size > 1) continue; delete i.a; delete i.b; }
            i.p = o.p.map(q => [q[0] + dx, q[1] + dy]);
          } else { i.x = o.x + dx; i.y = o.y + dy; }
          if (set.size > 40) D.els.get(i).setAttribute("transform", `translate(${dx} ${dy})`);
          else figure(i);
        }
        follow3();
        frame();
      };
      end = () => {
        if (far) { if (set.size > 40) set.forEach(figure); }
        else if (!add && hit.k != "pen" && hit.k != "line") { D.sel = new Set(kin(hit)); D.pending = hit; }
      };
    } else {
      const kept = add ? new Set(D.sel) : new Set();
      if (!add) D.sel.clear();
      drawstate();
      const r = svg("rect", { class: "on", "stroke-dasharray": "6 5" });
      move = p => {
        const x0 = Math.min(a[0], p[0]), y0 = Math.min(a[1], p[1]), x1 = Math.max(a[0], p[0]), y1 = Math.max(a[1], p[1]);
        D.sel = new Set(kept);
        D.drag = true;
        for (const i of D.items) { const b = bounds(i); if (b[0] >= x0 - 2 && b[2] <= x1 + 2 && b[1] >= y0 - 2 && b[3] <= y1 + 2) D.sel.add(i); }
        for (const i of D.items) if (i.g != null && D.sel.has(i) && !kin(i).every(q => D.sel.has(q))) kin(i).forEach(q => D.sel.delete(q));
        frame();
        for (const [k, v] of Object.entries({ x: x0, y: y0, width: x1 - x0, height: y1 - y0 })) r.setAttribute(k, v);
        Svg.append(r);
      };
      end = () => r.remove();
    }
    Svg.onpointermove = m => {
      if (!far && Math.hypot(m.clientX - e.clientX, m.clientY - e.clientY) < 5) return;
      far = true;
      const c = D.mode == "pen" && m.getCoalescedEvents ? m.getCoalescedEvents() : [];
      for (const q of c.length ? c : [m]) if (move) move(spotof(q));
    };
    Svg.onpointerup = Svg.onpointercancel = u => {
      Svg.onpointermove = Svg.onpointerup = Svg.onpointercancel = null;
      D.drag = false;
      D.pending = null;
      if (end) end(spotof(u));
      step(before);
      if (far && D.mode != "pen") sheetsize();
      if (D.pending) edit(D.pending);
      else drawstate();
    };
  });

  $("drawover").onpointerdown = e => { if (e.target.closest("button")) e.preventDefault(); };
  $("drawtools").onpointerdown = e => e.preventDefault();
  $("drawundo").onclick = () => back3(S.D.past, S.D.ahead);
  $("drawredo").onclick = () => back3(S.D.ahead, S.D.past);

  $("drawd").addEventListener("keydown", e => {
    const D = S.D;
    if ($("drawbox").hidden || !$("drawbusy").hidden) return;
    const mod = e.ctrlKey || e.metaKey, typing = e.target == $("drawtext");
    const a = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (e.key == "Escape" && (D.edit || D.mode || D.sel.size)) { e.preventDefault(); done2(); $("drawsvg").focus({ preventScroll: true }); return mode(null); }
    if (mod && e.code == "KeyZ") { e.preventDefault(); return e.shiftKey ? back3(D.ahead, D.past) : back3(D.past, D.ahead); }
    if (mod && e.code == "KeyY") { e.preventDefault(); return back3(D.ahead, D.past); }
    if (typing || e.target != $("drawsvg")) return;
    if (e.key == "Delete" || e.key == "Backspace") { e.preventDefault(); drop2(); }
    else if (mod && e.code == "KeyA") { e.preventDefault(); D.sel = new Set(D.items); drawstate(); }
    else if (e.key == "Enter" && D.sel.size == 1) { e.preventDefault(); const i = [...D.sel][0]; if (i.k != "pen" && i.k != "line") edit(i); }
    else if (a && D.sel.size) {
      e.preventDefault();
      const b = snapd(), s = e.shiftKey ? 20 : 4;
      for (const i of D.sel) {
        if (i.p) { if (i.a == null && i.b == null) i.p = i.p.map(p => [p[0] + a[0] * s, p[1] + a[1] * s]); }
        else { i.x += a[0] * s; i.y += a[1] * s; }
        figure(i);
      }
      follow3();
      step(b);
      drawstate();
    }
  });

  $("drawd").addEventListener("cancel", e => { e.preventDefault(); leavedraw(); });
  $("drawno").onclick = leavedraw;
  $("drawok").onclick = () => {
    const D = S.D;
    done2();
    return trying("drawerr", async () => {
      const items = full().map(bare);
      if (!items.length) throw new Bad(S.t.drawempty);
      const { id } = await call("drawing_put", { doc: S.paper, data: { wide: D.wide, s: D.s, items } });
      const tag = "[" + (S.L == "ar" ? "رسم " : "drawing ") + id + "]", old = D.old, at = D.at;
      closedraw();
      if (!old || !S.doc || !S.doc.pics[old] || $("words").value != S.doc.text) return hooks.block([tag], old ? hooks.aimed() : at);
      hooks.snap(null);
      const now = await swapped(old, id);
      if (now && S.doc.pics[now]) { hooks.select(mates(now)); hooks.caret(); }
    }, $("drawok"));
  };

  $("drawwords").onclick = () => busy2(S.t.readingwords, async job => {
    const D = S.D, wait = ms => new Promise(q => setTimeout(q, ms)), { key } = D.pic;
    if (!(await call("state")).agent) throw new Bad(S.t.nowordsagent);
    let r = await call("trace_words", { key });
    const id = r.id;
    while (r.text == null) {
      await wait(400);
      if (job.stop) return call("document", { id, stop: true }).catch(() => {});
      r = await call("document", { id });
      if (r.text == null && !r.agent) throw new Bad(S.t.nowordsagent);
    }
    const x = await call("trace_write", { key, text: r.text });
    if (job.stop) return;
    if (!x.words) { D.pic.done = true; throw new Bad(S.t.nowords); }
    const b = snapd();
    D.items = D.items.filter(i => !i.pic);
    D.items.push(...under2(x.data.items));
    D.pic.done = true;
    D.sel.clear();
    step(b);
    paintall();
  });

  addEventListener("resize", () => { if ($("drawd").open) { sheetsize(); frame(); } });
}
