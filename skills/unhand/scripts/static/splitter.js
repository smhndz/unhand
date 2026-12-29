// 2-Step Visual Letter Fixer (#splitd):
// Step 1: Visual letter picker bar (highlighting letters of selected word first when opened from page).
// Step 2: Side-by-side cropped letter shape cards with 1-click Exclude/Restore + collapsible Cut Drawer.
import { $, el, S, hooks } from "./state.js";
import { uiIcon } from "./i18n.js";
import { base, call } from "./api.js";

const BAND_COLORS = [
  [179, 38, 30],   // warm red
  [24, 42, 120],   // fountain blue
  [20, 97, 58],    // ink green
  [180, 95, 6],    // amber
  [107, 63, 29],   // walnut brown
];

const INK_RGB = [24, 42, 120];
const ZOOM_STEPS = [2, 2.75, 3.5, 4.5, 5.5, 7];

// Strip Arabic diacritics (tashkeel), tatweel, bidi format controls, whitespace, and cross-out tildes
// so token count always matches backend script.clean() + script.tokens().
const cleanWord = s => (s || "")
  .normalize("NFC")
  .replace(/[\p{Mn}\p{Cf}\p{Cc}\u0640\s~]/gu, "");

const splitTokens = s => cleanWord(s).match(/لا|لأ|لإ|لآ|./gu) || [];
const isArabicStr = s => /[\u0600-\u06ff]/.test(s);

let handName = "";
let lettersList = [];       // [{ char, arabic, active, skipped, unsure }]
let wordLetters = [];       // unique letters from selected word on page (if any)
let searchQuery = "";
let selectedChar = "";      // active letter char, or "__unsure__"
let gridPieces = [];        // pieces fetched for selectedChar

let cur = null;             // piece currently open in collapsible Cut Drawer
let curPixels = null;       // ImageData of cur
let zoomIndex = 2;          // index in ZOOM_STEPS (default 3.5x)
let scale = 3.5;
let dirtySaved = false;
let toastTimer = 0;

const pieceImgCache = new Map(); // `${handName}:${id}` -> Promise<ImageData|null>

function showToast(msg, isError = false) {
  const box = $("spstatus");
  if (!box) return;
  clearTimeout(toastTimer);
  if (!msg) {
    box.hidden = true;
    box.textContent = "";
    return;
  }
  box.textContent = msg;
  box.className = "sp-toast " + (isError ? "is-err" : "is-ok");
  box.hidden = false;
  if (!isError) {
    toastTimer = setTimeout(() => {
      box.hidden = true;
    }, 2600);
  }
}

function bandColor(tokenIndex, totalTokens, arabic) {
  const ci = arabic ? (totalTokens - 1 - tokenIndex) : tokenIndex;
  return BAND_COLORS[((ci % BAND_COLORS.length) + BAND_COLORS.length) % BAND_COLORS.length];
}

function cssRgb(rgb, a = 1) {
  return a < 1 ? `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${a})` : `rgb(${rgb[0]},${rgb[1]},${rgb[2]})`;
}

function edgesOf(piece) {
  if (Array.isArray(piece.edges) && piece.edges.length == (piece.toks ? piece.toks.length + 1 : 0)) {
    return piece.edges;
  }
  const a = piece.span ? piece.span[0] : 0;
  const b = piece.span ? piece.span[1] : piece.width;
  return [a, ...(piece.cuts || []), b];
}

function inferFormKey(piece, tokIdx) {
  if (tokIdx < 0) return "alone";
  const whole = piece.whole || [];
  if (piece.toks && piece.toks.length > 1 && whole.includes(tokIdx)) {
    return "joined";
  }
  if (Array.isArray(piece.forms) && piece.forms[tokIdx]) {
    const f = piece.forms[tokIdx];
    if (f == "start" || f == "middle" || f == "end" || f == "alone") return f;
  }
  const n = piece.toks ? piece.toks.length : 1;
  if (!piece.arabic || n <= 1) return "alone";
  // piece.toks is stored in visual left-to-right order:
  // rightmost (n - 1) is the first letter of the Arabic joined piece; leftmost (0) is the final letter.
  if (tokIdx == n - 1) return "start";
  if (tokIdx == 0) return "end";
  return "middle";
}

function formLabel(piece, tokIdx) {
  const t = S.t;
  const key = inferFormKey(piece, tokIdx);
  return key == "start" ? t.sp_form_start
    : key == "middle" ? t.sp_form_middle
    : key == "end" ? t.sp_form_end
    : key == "joined" ? t.sp_form_joined
    : t.sp_form_alone;
}

function extractWordLetters(rawWord, knownChars) {
  const cleaned = cleanWord(rawWord);
  if (!cleaned) return [];
  const out = [];
  const add = ch => {
    if (ch && !out.includes(ch)) out.push(ch);
  };
  for (const tok of splitTokens(cleaned)) {
    if (!knownChars.size || knownChars.has(tok)) add(tok);
    if (tok.length > 1) {
      for (const ch of [...tok]) {
        if (!knownChars.size || knownChars.has(ch)) add(ch);
      }
    } else if (knownChars.size && !knownChars.has(tok)) {
      add(tok);
    }
  }
  return out;
}

async function fetchLetterSummary() {
  try {
    const r = await fetch(base + "/letter-shapes?name=" + encodeURIComponent(handName));
    if (r.ok) {
      const data = await r.json();
      if (data && Array.isArray(data.letters)) return data.letters;
    }
  } catch {
    // Fallback below
  }
  // Graceful fallback: aggregate from /pieces?filter=all&limit=200
  const r = await fetch(base + "/pieces?name=" + encodeURIComponent(handName) + "&filter=all&offset=0&limit=200");
  const data = await r.json().catch(() => ({ items: [] }));
  if (!r.ok) throw new Error(data.error || String(r.status));
  const map = new Map();
  for (const p of data.items || []) {
    for (const tok of p.toks || []) {
      let entry = map.get(tok);
      if (!entry) {
        entry = { char: tok, arabic: isArabicStr(tok), active: 0, skipped: 0, unsure: 0 };
        map.set(tok, entry);
      }
      if (p.status == "skip") entry.skipped++;
      else entry.active++;
      if (p.unsure || p.odd) entry.unsure++;
    }
  }
  return [...map.values()].sort((a, b) => (b.arabic - a.arabic) || a.char.localeCompare(b.char, "ar"));
}

function loadPieceImageData(piece) {
  const cacheKey = handName + ":" + piece.id;
  if (pieceImgCache.has(cacheKey)) return pieceImgCache.get(cacheKey);
  const job = (async () => {
    const im = new Image();
    im.src = base + "/piece-img?name=" + encodeURIComponent(handName) + "&id=" + encodeURIComponent(piece.id);
    const ok = await im.decode().then(() => true, () => false);
    if (!ok) return null;
    const off = document.createElement("canvas");
    off.width = im.naturalWidth || piece.width || 1;
    off.height = im.naturalHeight || piece.height || 1;
    const ctx = off.getContext("2d");
    ctx.drawImage(im, 0, 0);
    return ctx.getImageData(0, 0, off.width, off.height);
  })();
  pieceImgCache.set(cacheKey, job);
  return job;
}

function makeLetterPill(item, isWordPill = false) {
  const btn = el("button", {
    type: "button",
    className: "sp-letter-pill" + (isWordPill ? " is-word-pill" : ""),
    onclick: () => selectLetter(item.char),
  },
    el("b", { dir: "auto", textContent: item.char }),
    el("small", { textContent: String(item.active) })
  );
  if (item.unsure > 0) btn.append(el("i", { className: "sp-dot" }));
  btn.setAttribute("aria-pressed", selectedChar === item.char);
  return btn;
}

function renderLetterBars() {
  const t = S.t;
  const byChar = new Map(lettersList.map(x => [x.char, x]));

  // Word letters highlight bar (when opened from a selected word on the page)
  const wordBox = $("spwordbox");
  const wordWrap = $("spwordletters");
  if (wordLetters.length) {
    wordBox.hidden = false;
    wordWrap.replaceChildren(...wordLetters.map(ch => {
      const info = byChar.get(ch) || { char: ch, arabic: isArabicStr(ch), active: 0, skipped: 0, unsure: 0 };
      return makeLetterPill(info, true);
    }));
  } else {
    wordBox.hidden = true;
    wordWrap.replaceChildren();
  }

  // Main letter bar
  const q = cleanWord(searchQuery).toLowerCase();
  const filtered = q
    ? lettersList.filter(x => x.char.toLowerCase().includes(q) || cleanWord(x.char).toLowerCase().includes(q))
    : lettersList;

  const pills = [];
  const totalUnsure = lettersList.reduce((acc, x) => acc + (x.unsure || 0), 0);
  if (totalUnsure > 0 && !q) {
    const uBtn = el("button", {
      type: "button",
      className: "sp-letter-pill is-unsure-pill",
      onclick: () => selectLetter("__unsure__"),
    },
      el("b", { textContent: t.sp_unsure_pill }),
      el("small", { textContent: String(totalUnsure) })
    );
    uBtn.setAttribute("aria-pressed", selectedChar === "__unsure__");
    pills.push(uBtn);
  }

  for (const item of filtered) {
    pills.push(makeLetterPill(item, false));
  }

  if (!pills.length) {
    $("spletters").replaceChildren(el("span", { className: "soft", textContent: lettersList.length ? t.sp_empty : t.sp_no_letters }));
  } else {
    $("spletters").replaceChildren(...pills);
  }
}

async function selectLetter(ch) {
  selectedChar = ch;
  closeDrawer();
  renderLetterBars();
  await fetchLetterPieces();
}

async function fetchLetterPieces() {
  const t = S.t;
  if (!selectedChar) {
    gridPieces = [];
    renderShapesGrid();
    return;
  }
  const params = new URLSearchParams({
    name: handName,
    offset: "0",
    limit: "60",
  });
  if (selectedChar === "__unsure__") {
    params.set("filter", "unsure");
  } else {
    params.set("filter", "letter");
    params.set("q", selectedChar);
  }
  try {
    const r = await fetch(base + "/pieces?" + params.toString());
    const data = await r.json().catch(() => ({ error: r.status }));
    if (!r.ok) throw new Error(data.error || String(r.status));
    gridPieces = data.items || [];
    renderShapesGrid();
  } catch (e) {
    gridPieces = [];
    renderShapesGrid(e.message);
  }
}

function matchingOccurrences(pieces, ch) {
  if (ch === "__unsure__") {
    return pieces.map(piece => ({ piece, tokIdx: -1 }));
  }
  const target = cleanWord(ch) || ch;
  const cards = [];
  for (const piece of pieces) {
    const toks = piece.toks || [];
    const hits = [];
    toks.forEach((tok, i) => {
      if (tok === ch || cleanWord(tok) === target || tok.includes(target)) hits.push(i);
    });
    if (!hits.length) hits.push(0);
    for (const tokIdx of hits) {
      cards.push({ piece, tokIdx });
    }
  }
  return cards;
}

function drawCroppedLetter(canvas, imgData, piece, tokIdx) {
  const w = imgData.width, h = imgData.height;
  const edges = edgesOf(piece);
  const isSlice = tokIdx >= 0 && tokIdx + 1 < edges.length;
  const x0 = Math.max(0, Math.min(w - 1, Math.floor(isSlice ? edges[tokIdx] : edges[0])));
  const x1 = Math.max(x0 + 1, Math.min(w, Math.ceil(isSlice ? edges[tokIdx + 1] : edges[edges.length - 1])));

  const hasNeighbors = isSlice && piece.toks && piece.toks.length > 1;
  const ctxPad = hasNeighbors ? Math.min(26, Math.max(10, Math.round((x1 - x0) * 0.48))) : 6;
  const cx0 = Math.max(0, x0 - ctxPad);
  const cx1 = Math.min(w, x1 + ctxPad);

  // Find vertical ink bounding box within [cx0..cx1]
  let yMin = h, yMax = 0;
  for (let y = 0; y < h; y++) {
    const row = y * w * 4;
    for (let x = cx0; x < cx1; x++) {
      if (imgData.data[row + x * 4] < 242) {
        if (y < yMin) yMin = y;
        if (y > yMax) yMax = y;
      }
    }
  }
  if (yMin > yMax) { yMin = 0; yMax = h - 1; }
  const cy0 = Math.max(0, yMin - 5);
  const cy1 = Math.min(h, yMax + 6);

  const cw = Math.max(1, cx1 - cx0);
  const ch = Math.max(1, cy1 - cy0);
  canvas.width = cw;
  canvas.height = ch;

  const ctx = canvas.getContext("2d");
  const out = ctx.createImageData(cw, ch);
  for (let y = 0; y < ch; y++) {
    const sy = cy0 + y;
    for (let x = 0; x < cw; x++) {
      const sx = cx0 + x;
      const si = (sy * w + sx) * 4;
      const di = (y * cw + x) * 4;
      const ink = (255 - imgData.data[si]) / 255;
      const inTarget = sx >= x0 && sx < x1;
      if (ink > 0.03) {
        const strength = inTarget ? ink : ink * 0.16;
        out.data[di] = Math.round(255 - strength * (255 - INK_RGB[0]));
        out.data[di + 1] = Math.round(255 - strength * (255 - INK_RGB[1]));
        out.data[di + 2] = Math.round(255 - strength * (255 - INK_RGB[2]));
        out.data[di + 3] = Math.round(255 * Math.min(1, strength * 1.35 + (inTarget ? 0.15 : 0)));
      } else {
        out.data[di] = 0;
        out.data[di + 1] = 0;
        out.data[di + 2] = 0;
        out.data[di + 3] = 0;
      }
    }
  }
  ctx.putImageData(out, 0, 0);

  // Subtle vertical cut hairlines when joined with neighbors
  if (hasNeighbors) {
    ctx.save();
    ctx.strokeStyle = "rgba(179, 38, 30, 0.28)";
    ctx.lineWidth = 1;
    ctx.setLineDash([2, 2]);
    for (const bx of [x0 - cx0, x1 - cx0]) {
      if (bx > 1 && bx < cw - 1) {
        ctx.beginPath();
        ctx.moveTo(bx + 0.5, 0);
        ctx.lineTo(bx + 0.5, ch);
        ctx.stroke();
      }
    }
    ctx.restore();
  }

  const dispScale = Math.max(1.2, Math.min(76 / ch, 148 / cw, 3.1));
  canvas.style.width = Math.round(cw * dispScale) + "px";
  canvas.style.height = Math.round(ch * dispScale) + "px";
}

function renderShapesGrid(errMsg = "") {
  const t = S.t;
  const grid = $("spgrid");
  const empty = $("spempty");

  $("spstep2title").textContent = selectedChar === "__unsure__"
    ? t.sp_shapes_unsure
    : selectedChar
      ? t.sp_shapes_of(selectedChar)
      : "";

  const entries = matchingOccurrences(gridPieces, selectedChar);
  const activeCount = entries.filter(e => e.piece.status != "skip").length;
  const skippedCount = entries.length - activeCount;
  $("spcount").textContent = entries.length ? t.sp_summary(activeCount, skippedCount) : "";

  if (!entries.length) {
    grid.replaceChildren();
    empty.hidden = false;
    empty.textContent = errMsg || (lettersList.length ? t.sp_empty : t.sp_no_letters);
    return;
  }

  empty.hidden = true;
  grid.replaceChildren(...entries.map(({ piece, tokIdx }) => {
    const skipped = piece.status == "skip";
    const editing = cur && cur.id == piece.id && !$("spdrawer").hidden;
    const canvas = document.createElement("canvas");
    const cropBox = el("div", { className: "sp-crop-box" }, canvas);

    loadPieceImageData(piece).then(imgData => {
      if (imgData && canvas.isConnected) drawCroppedLetter(canvas, imgData, piece, tokIdx);
    });

    const meta = el("div", { className: "sp-card-meta" },
      el("span", { className: "sp-form-tag", textContent: selectedChar === "__unsure__" ? piece.text : formLabel(piece, tokIdx) })
    );
    if (skipped) {
      meta.append(el("span", { className: "sp-skip-tag", textContent: t.sp_excluded_badge }));
    } else if (piece.toks && piece.toks.length > 1 && selectedChar !== "__unsure__") {
      meta.append(el("span", { className: "sp-word-ctx", dir: "auto", textContent: t.sp_from_word(piece.text) }));
    }

    const toggleBtn = el("button", {
      type: "button",
      className: "act-btn " + (skipped ? "sp-restore-btn" : "sp-exclude-btn"),
      onclick: () => togglePieceStatus(piece, toggleBtn),
    },
      uiIcon(skipped ? "restore" : "exclude"),
      el("span", { textContent: skipped ? t.sp_restore : t.sp_exclude })
    );

    const acts = el("div", { className: "sp-card-acts" }, toggleBtn);
    if ((piece.toks && piece.toks.length > 1) || selectedChar === "__unsure__") {
      const cutBtn = el("button", {
        type: "button",
        className: "act-btn sp-cut-btn",
        onclick: () => openCutDrawer(piece),
      },
        uiIcon("scissors"),
        el("span", { textContent: t.sp_adjust_cut })
      );
      acts.append(cutBtn);
    }

    const card = el("div", {
      className: "sp-card" + (skipped ? " is-skipped" : "") + (editing ? " is-editing" : ""),
    }, cropBox, meta, acts);
    card.dataset.pid = piece.id;
    return card;
  }));
}

function adjustLocalLetterCounts(piece, wasSkip, nowSkip) {
  if (wasSkip === nowSkip) return;
  const seenToks = new Set(piece.toks || []);
  for (const tok of seenToks) {
    const entry = lettersList.find(x => x.char === tok);
    if (!entry) continue;
    if (nowSkip) {
      entry.active = Math.max(0, entry.active - 1);
      entry.skipped = (entry.skipped || 0) + 1;
    } else {
      entry.active = (entry.active || 0) + 1;
      entry.skipped = Math.max(0, (entry.skipped || 0) - 1);
    }
    if (piece.unsure || piece.odd) {
      entry.unsure = Math.max(0, (entry.unsure || 0) - 1);
    }
  }
}

async function togglePieceStatus(piece, btn) {
  const wasSkip = piece.status == "skip";
  const nextStatus = wasSkip ? "ok" : "skip";
  if (btn) btn.disabled = true;
  try {
    const updated = await call("piece-update", {
      name: handName,
      id: piece.id,
      status: nextStatus,
    });
    adjustLocalLetterCounts(piece, wasSkip, updated.status == "skip");
    gridPieces = gridPieces.map(p => p.id === piece.id ? updated : p);
    if (cur && cur.id === piece.id) cur.status = updated.status;
    dirtySaved = true;
    renderLetterBars();
    renderShapesGrid();
    showToast(updated.status == "skip" ? S.t.sp_excluded_msg : S.t.sp_restored_msg);
  } catch (e) {
    showToast(e.message, true);
    if (btn) btn.disabled = false;
  }
}

// ---- Collapsible Cut Drawer (for multi-letter pieces)

function closeDrawer() {
  cur = null;
  curPixels = null;
  if ($("spdrawer")) $("spdrawer").hidden = true;
  if ($("spgrid")) {
    $("spgrid").querySelectorAll(".sp-card.is-editing").forEach(c => c.classList.remove("is-editing"));
  }
}

async function openCutDrawer(piece) {
  cur = {
    ...piece,
    toks: [...(piece.toks || [])],
    cuts: [...(piece.cuts || [])],
    span: piece.span ? [...piece.span] : [0, piece.width],
    whole: [...(piece.whole || [])],
  };
  $("spdrawer").hidden = false;
  $("sptext").value = cur.text;
  $("sptext").dir = cur.arabic ? "rtl" : "ltr";
  syncWholeCheckbox();
  syncZoomUI();

  $("spgrid").querySelectorAll(".sp-card").forEach(c => {
    c.classList.toggle("is-editing", c.dataset.pid == String(piece.id));
  });

  curPixels = await loadPieceImageData(piece);
  if (!cur || cur.id !== piece.id || !curPixels) return;
  renderDrawerCanvas();
  renderDrawerHandles();
  renderPreviewStrip();
  requestAnimationFrame(() => {
    $("spdrawer").scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
}

function syncWholeCheckbox() {
  if (!cur) return;
  const allWhole = cur.toks.length > 0 && cur.whole.length >= cur.toks.length;
  $("spwhole").checked = allWhole;
  $("spwhole").indeterminate = cur.whole.length > 0 && cur.whole.length < cur.toks.length;
}

function syncZoomUI() {
  scale = ZOOM_STEPS[zoomIndex];
  if ($("spzoomlabel")) $("spzoomlabel").textContent = `${scale}×`;
  if ($("spzoomout")) $("spzoomout").disabled = zoomIndex <= 0;
  if ($("spzoomin")) $("spzoomin").disabled = zoomIndex >= ZOOM_STEPS.length - 1;
}

function renderDrawerCanvas() {
  if (!cur || !curPixels) return;
  const w = curPixels.width, h = curPixels.height;
  scale = ZOOM_STEPS[zoomIndex];

  const cssW = Math.round(w * scale);
  const cssH = Math.round(h * scale);
  $("spstage").style.width = cssW + "px";
  $("spstage").style.height = cssH + "px";

  const canvas = $("spcanvas");
  canvas.width = w;
  canvas.height = h;
  canvas.style.width = cssW + "px";
  canvas.style.height = cssH + "px";
  const ctx = canvas.getContext("2d");

  const out = ctx.createImageData(w, h);
  const srcData = curPixels.data;
  const dstData = out.data;
  const edges = edgesOf(cur);
  const nToks = Math.max(1, cur.toks.length);
  const colors = Array.from({ length: nToks }, (_, i) => bandColor(i, nToks, cur.arabic));

  const colBand = new Int32Array(w);
  for (let x = 0; x < w; x++) {
    let b = nToks - 1;
    for (let k = 0; k < cur.cuts.length; k++) {
      if (x < cur.cuts[k]) { b = k; break; }
    }
    colBand[x] = b;
  }

  for (let y = 0; y < h; y++) {
    const rowOff = y * w * 4;
    for (let x = 0; x < w; x++) {
      const i = rowOff + x * 4;
      const gray = srcData[i];
      const c = colors[colBand[x]];
      const ink = (255 - gray) / 255;
      if (ink > 0.04) {
        dstData[i] = Math.round(255 - ink * (255 - c[0]));
        dstData[i + 1] = Math.round(255 - ink * (255 - c[1]));
        dstData[i + 2] = Math.round(255 - ink * (255 - c[2]));
        dstData[i + 3] = 255;
      } else {
        const inside = x >= edges[0] && x <= edges[edges.length - 1];
        dstData[i] = inside ? Math.round(255 * 0.95 + c[0] * 0.05) : 253;
        dstData[i + 1] = inside ? Math.round(255 * 0.95 + c[1] * 0.05) : 253;
        dstData[i + 2] = inside ? Math.round(255 * 0.95 + c[2] * 0.05) : 253;
        dstData[i + 3] = 255;
      }
    }
  }
  ctx.putImageData(out, 0, 0);

  ctx.save();
  ctx.strokeStyle = "rgba(100,115,110,0.45)";
  ctx.lineWidth = Math.max(1, 1 / scale);
  ctx.setLineDash([3, 3]);
  for (const bx of [edges[0], edges[edges.length - 1]]) {
    ctx.beginPath();
    ctx.moveTo(bx + 0.5, 0);
    ctx.lineTo(bx + 0.5, h);
    ctx.stroke();
  }
  ctx.restore();
}

function renderDrawerHandles() {
  if (!cur) return;
  $("spstage").querySelectorAll(".sp-cut").forEach(e => e.remove());
  const minBound = Math.max(1, cur.span ? cur.span[0] + 1 : 1);
  const maxBound = Math.min((cur.width || 2) - 1, cur.span ? cur.span[1] - 1 : (cur.width || 2) - 1);

  cur.cuts.forEach((x, i) => {
    const handle = el("button", {
      type: "button",
      className: "sp-cut",
      ariaLabel: `cut ${i + 1}`,
    });
    handle.style.left = x * scale + "px";

    const updateCut = rawX => {
      const lo = i == 0 ? minBound : cur.cuts[i - 1] + 2;
      const hi = i == cur.cuts.length - 1 ? maxBound : cur.cuts[i + 1] - 2;
      if (lo > hi) return;
      const clamped = Math.round(Math.min(hi, Math.max(lo, rawX)));
      if (clamped == cur.cuts[i]) return;
      cur.cuts[i] = clamped;
      handle.style.left = clamped * scale + "px";
      renderDrawerCanvas();
      renderPreviewStrip();
    };

    handle.onpointerdown = e => {
      e.preventDefault();
      handle.setPointerCapture(e.pointerId);
      handle.classList.add("dragging");
      handle.onpointermove = m => {
        const rect = $("spstage").getBoundingClientRect();
        updateCut((m.clientX - rect.left) / scale);
      };
    };
    handle.onpointerup = handle.onpointercancel = () => {
      handle.classList.remove("dragging");
      handle.onpointermove = null;
    };
    handle.onkeydown = e => {
      if (e.key == "ArrowLeft") { e.preventDefault(); updateCut(cur.cuts[i] - 1); }
      if (e.key == "ArrowRight") { e.preventDefault(); updateCut(cur.cuts[i] + 1); }
    };
    $("spstage").append(handle);
  });
}

function renderPreviewStrip() {
  if (!cur || !curPixels) return;
  const strip = $("spstrip");
  const edges = [cur.span ? cur.span[0] : 0, ...cur.cuts, cur.span ? cur.span[1] : cur.width];
  const nToks = cur.toks.length;
  const order = Array.from({ length: nToks }, (_, i) => cur.arabic ? nToks - 1 - i : i);
  const wholeSet = new Set(cur.whole);

  strip.dir = cur.arabic ? "rtl" : "ltr";
  strip.replaceChildren(...order.map(tokIdx => {
    const x0 = Math.max(0, Math.floor(edges[tokIdx]));
    const x1 = Math.min(curPixels.width, Math.ceil(edges[tokIdx + 1]));
    const cw = Math.max(1, x1 - x0);
    const ch = curPixels.height;
    const c = bandColor(tokIdx, nToks, cur.arabic);

    const mini = document.createElement("canvas");
    mini.width = cw;
    mini.height = ch;
    const mctx = mini.getContext("2d");
    const mdata = mctx.createImageData(cw, ch);
    for (let y = 0; y < ch; y++) {
      for (let x = 0; x < cw; x++) {
        const si = (y * curPixels.width + (x0 + x)) * 4;
        const di = (y * cw + x) * 4;
        const ink = (255 - curPixels.data[si]) / 255;
        mdata.data[di] = Math.round(255 - ink * (255 - c[0]));
        mdata.data[di + 1] = Math.round(255 - ink * (255 - c[1]));
        mdata.data[di + 2] = Math.round(255 - ink * (255 - c[2]));
        mdata.data[di + 3] = 255;
      }
    }
    mctx.putImageData(mdata, 0, 0);

    const isWhole = wholeSet.has(tokIdx);
    const card = el("button", {
      type: "button",
      className: "sp-tile" + (isWhole ? " whole-on" : ""),
      title: S.t.sp_whole_tip,
      onclick: () => {
        if (wholeSet.has(tokIdx)) wholeSet.delete(tokIdx);
        else wholeSet.add(tokIdx);
        cur.whole = [...wholeSet].sort((a, b) => a - b);
        syncWholeCheckbox();
        renderPreviewStrip();
      },
    },
      mini,
      el("span", { className: "sp-tok", textContent: cur.toks[tokIdx], style: `color:${cssRgb(c)}` })
    );
    card.style.borderColor = isWhole ? cssRgb(c) : "";
    return card;
  }));
}

async function saveDrawerCut() {
  if (!cur) return;
  const btn = $("spsave");
  btn.disabled = true;
  const cleanedText = cleanWord($("sptext").value);
  if (!cleanedText) {
    btn.disabled = false;
    return;
  }
  try {
    const updated = await call("piece-update", {
      name: handName,
      id: cur.id,
      status: cur.status == "skip" ? "skip" : "ok",
      text: cleanedText,
      cuts: cur.cuts,
      whole: cur.whole,
    });
    dirtySaved = true;
    showToast(S.t.sp_saved);
    lettersList = await fetchLetterSummary();
    await fetchLetterPieces();
    const stillHere = gridPieces.find(p => p.id === updated.id);
    if (stillHere) {
      await openCutDrawer(stillHere);
    } else {
      closeDrawer();
    }
    renderLetterBars();
  } catch (e) {
    showToast(e.message, true);
  } finally {
    btn.disabled = false;
  }
}

export async function openSplitter(name, opts = {}) {
  handName = name || S.hand;
  if (!handName) return;
  dirtySaved = false;
  searchQuery = "";
  if ($("spq")) $("spq").value = "";
  showToast("");
  closeDrawer();

  $("sphand").textContent = hooks.title ? hooks.title(handName) : handName;
  $("splitd").showModal();

  try {
    lettersList = await fetchLetterSummary();
  } catch (e) {
    lettersList = [];
    showToast(e.message, true);
  }

  const knownChars = new Set(lettersList.map(x => x.char));
  const rawWord = opts.word || opts.q || "";
  wordLetters = rawWord ? extractWordLetters(rawWord, knownChars) : [];

  const firstFromWord = wordLetters.find(ch => knownChars.has(ch)) || wordLetters[0] || "";
  const initialChar = firstFromWord || (lettersList[0] ? lettersList[0].char : "");
  selectedChar = initialChar;
  renderLetterBars();
  await fetchLetterPieces();
}

export function refreshLabels() {
  if ($("splitd") && $("splitd").open) {
    renderLetterBars();
    renderShapesGrid();
    if (cur && !$("spdrawer").hidden) {
      renderPreviewStrip();
    }
  }
}

export function initSplitter() {
  const dlg = $("splitd");
  if (!dlg) return;

  $("spclose").onclick = () => dlg.close();
  dlg.onclick = e => { if (e.target == dlg) dlg.close(); };

  // Native close event catches Done button, backdrop click, AND Escape key!
  dlg.addEventListener("close", () => {
    closeDrawer();
    if (dirtySaved && S.view == "write" && S.hand == handName) {
      dirtySaved = false;
      S.stale = true;
      if ($("words").value.trim()) hooks.preview(true);
      else hooks.draw();
    }
  });

  $("spq").oninput = () => {
    searchQuery = $("spq").value;
    renderLetterBars();
    const q = cleanWord(searchQuery);
    if (q) {
      const exact = lettersList.find(x => x.char === q || cleanWord(x.char) === q);
      if (exact && selectedChar !== exact.char) {
        selectLetter(exact.char);
      }
    }
  };

  $("spdrawerclose").onclick = () => closeDrawer();

  $("spzoomout").onclick = () => {
    if (zoomIndex > 0) {
      zoomIndex--;
      syncZoomUI();
      renderDrawerCanvas();
      renderDrawerHandles();
    }
  };
  $("spzoomin").onclick = () => {
    if (zoomIndex < ZOOM_STEPS.length - 1) {
      zoomIndex++;
      syncZoomUI();
      renderDrawerCanvas();
      renderDrawerHandles();
    }
  };

  $("sptext").oninput = () => {
    if (!cur) return;
    const rawVal = $("sptext").value;
    const rawToks = splitTokens(rawVal);
    if (!rawToks.length) return;
    const ar = isArabicStr(rawToks[0]);
    const visualToks = ar ? [...rawToks].reverse() : rawToks;
    cur.text = cleanWord(rawVal);
    cur.arabic = ar;
    if (visualToks.length != cur.toks.length) {
      const a = cur.span ? cur.span[0] : 0;
      const b = cur.span ? cur.span[1] : cur.width;
      const m = visualToks.length;
      cur.cuts = Array.from({ length: Math.max(0, m - 1) }, (_, i) => Math.round(a + (b - a) * (i + 1) / m));
      cur.whole = [];
    }
    cur.toks = visualToks;
    delete cur.edges;
    delete cur.forms;
    syncWholeCheckbox();
    renderDrawerCanvas();
    renderDrawerHandles();
    renderPreviewStrip();
  };

  $("spwhole").onchange = () => {
    if (!cur) return;
    cur.whole = $("spwhole").checked ? cur.toks.map((_, i) => i) : [];
    renderPreviewStrip();
  };

  $("spsave").onclick = () => saveDrawerCut();
}
