// Custom paper templates: upload image/PDF and visually calibrate margins & line guides.
import { $, S, kept, hooks } from "./state.js";
import { base, call, remember } from "./api.js";

const PRESETS = {
  a4: [210, 297],
  a5: [148, 210],
  a3: [297, 420],
  letter: [215.9, 279.4],
};

let editingId = null;
let pendingFile = null;
let objectUrl = null;
const bgVersions = new Map();

let geo = {
  page_w: 210,
  page_h: 297,
  top: 25,
  right: 20,
  bottom: 25,
  left: 20,
  first_line: 25,
  line_spacing: 9,
};

function setStatus(msg, isError = false) {
  const box = $("tplstatus");
  if (!box) return;
  box.textContent = msg || "";
  box.className = isError ? "err" : "vok";
}

function revokeObjectUrl() {
  if (objectUrl) {
    URL.revokeObjectURL(objectUrl);
    objectUrl = null;
  }
}

export function templateBgUrl(tid) {
  const v = bgVersions.get(tid) || 1;
  return `${base}/template-bg?id=${encodeURIComponent(tid)}&v=${v}`;
}

export function getTemplate(paperVal) {
  if (!paperVal || !String(paperVal).startsWith("template:")) return null;
  const tid = String(paperVal).slice(9);
  return (S.templates || []).find(t => t.id === tid) || null;
}

export async function loadTemplates() {
  try {
    const r = await fetch(base + "/templates");
    if (!r.ok) return S.templates || [];
    const data = await r.json();
    S.templates = Array.isArray(data.templates) ? data.templates : [];
  } catch {
    S.templates = S.templates || [];
  }
  return S.templates;
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function round1(v) {
  return Math.round(v * 10) / 10;
}

function detectPreset(w, h) {
  for (const [k, [pw, ph]] of Object.entries(PRESETS)) {
    if (Math.abs(w - pw) < 0.2 && Math.abs(h - ph) < 0.2) return k;
  }
  return "custom";
}

function syncInputsFromGeo() {
  $("tplw").value = round1(geo.page_w);
  $("tplh").value = round1(geo.page_h);
  $("tplpreset").value = detectPreset(geo.page_w, geo.page_h);
  $("tpltop").value = round1(geo.top);
  $("tplright").value = round1(geo.right);
  $("tplbottom").value = round1(geo.bottom);
  $("tplleft").value = round1(geo.left);
  $("tplfirst").value = round1(geo.first_line);
  $("tplspace").value = round1(geo.line_spacing);
}

function readGeoFromInputs() {
  geo.page_w = clamp(parseFloat($("tplw").value) || 210, 20, 1000);
  geo.page_h = clamp(parseFloat($("tplh").value) || 297, 20, 1000);
  geo.left = clamp(parseFloat($("tplleft").value) || 0, 0, Math.max(0, geo.page_w - 10));
  geo.right = clamp(parseFloat($("tplright").value) || 0, 0, Math.max(0, geo.page_w - geo.left - 5));
  geo.top = clamp(parseFloat($("tpltop").value) || 0, 0, Math.max(0, geo.page_h - 10));
  geo.bottom = clamp(parseFloat($("tplbottom").value) || 0, 0, Math.max(0, geo.page_h - geo.top - 5));
  geo.first_line = clamp(parseFloat($("tplfirst").value) || geo.top || 25, 1, geo.page_h - 1);
  geo.line_spacing = clamp(parseFloat($("tplspace").value) || 9, 2, geo.page_h);
  $("tplpreset").value = detectPreset(geo.page_w, geo.page_h);
}

function renderOverlay() {
  const stage = $("tplstage");
  if (!stage) return;
  stage.style.aspectRatio = `${geo.page_w} / ${geo.page_h}`;

  const lPct = (geo.left / geo.page_w) * 100;
  const rPct = (geo.right / geo.page_w) * 100;
  const tPct = (geo.top / geo.page_h) * 100;
  const bPct = (geo.bottom / geo.page_h) * 100;

  const box = $("tplbox");
  box.style.left = lPct + "%";
  box.style.right = rPct + "%";
  box.style.top = tPct + "%";
  box.style.bottom = bPct + "%";

  const svgEl = $("tpllines");
  svgEl.setAttribute("viewBox", `0 0 ${geo.page_w} ${geo.page_h}`);
  let paths = "";
  const x0 = geo.left;
  const x1 = geo.page_w - geo.right;
  const maxY = geo.page_h - geo.bottom;
  let count = 0;
  for (let y = geo.first_line; y <= maxY + 0.01 && count < 120; y += geo.line_spacing, count++) {
    const stroke = count === 0 ? "#c2593f" : count === 1 ? "#274a41" : "#274a4188";
    const sw = count < 2 ? 0.65 : 0.4;
    paths += `<line x1="${x0}" y1="${y}" x2="${x1}" y2="${y}" stroke="${stroke}" stroke-width="${sw}" stroke-dasharray="${count === 0 ? "none" : "2 1.5"}"/>`;
  }
  svgEl.innerHTML = paths;

  const h1 = $("tplh1");
  const h2 = $("tplh2");
  h1.style.top = clamp((geo.first_line / geo.page_h) * 100, 0, 100) + "%";
  const y2 = geo.first_line + geo.line_spacing;
  h2.hidden = y2 > geo.page_h;
  h2.style.top = clamp((y2 / geo.page_h) * 100, 0, 100) + "%";
}

function setPreviewImage(src, isPdfPlaceholder = false) {
  const img = $("tplbg");
  const note = $("tplpdfnote");
  if (src) {
    img.src = src;
    img.hidden = false;
    note.hidden = true;
  } else {
    img.removeAttribute("src");
    img.hidden = true;
    note.hidden = !isPdfPlaceholder;
  }
}

export function refreshLabels() {
  if (!$("tpld") || !$("tpld").open) return;
  $("tpltitle").textContent = editingId ? S.t.tpl_title_edit : S.t.tpl_title_new;
  if (!pendingFile && !editingId) {
    $("tplfilename").textContent = S.t.tpl_nofile;
  }
}

export function openTemplateModal(editTid = null) {
  editingId = editTid || null;
  pendingFile = null;
  revokeObjectUrl();
  $("tplfile").value = "";
  setStatus("");

  const existing = editingId ? (S.templates || []).find(t => t.id === editingId) : null;
  if (existing) {
    $("tplname").value = existing.name || "";
    geo = {
      page_w: Number(existing.page_mm?.[0]) || 210,
      page_h: Number(existing.page_mm?.[1]) || 297,
      top: Number(existing.margins_mm?.top) ?? 25,
      right: Number(existing.margins_mm?.right) ?? 20,
      bottom: Number(existing.margins_mm?.bottom) ?? 25,
      left: Number(existing.margins_mm?.left) ?? 20,
      first_line: Number(existing.first_line_mm) || 25,
      line_spacing: Number(existing.line_spacing_mm) || 9,
    };
    $("tplfilename").textContent = S.t.tpl_keepbg;
    setPreviewImage(templateBgUrl(editingId), false);
    $("tpldel").hidden = false;
  } else {
    editingId = null;
    $("tplname").value = "";
    geo = {
      page_w: 210,
      page_h: 297,
      top: 25,
      right: 20,
      bottom: 25,
      left: 20,
      first_line: 25,
      line_spacing: 9,
    };
    $("tplfilename").textContent = S.t.tpl_nofile;
    setPreviewImage("", false);
    $("tpldel").hidden = true;
  }

  $("tpltitle").textContent = editingId ? S.t.tpl_title_edit : S.t.tpl_title_new;
  syncInputsFromGeo();
  renderOverlay();
  $("tpld").showModal();
}

function handleFileChange(e) {
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  pendingFile = f;
  $("tplfilename").textContent = f.name;
  if (!$("tplname").value.trim()) {
    $("tplname").value = f.name.replace(/\.[^.]+$/, "").slice(0, 60);
  }
  revokeObjectUrl();
  const isPdf = f.type === "application/pdf" || /\.pdf$/i.test(f.name);
  if (isPdf) {
    setPreviewImage("", true);
  } else {
    objectUrl = URL.createObjectURL(f);
    setPreviewImage(objectUrl, false);
  }
  setStatus("");
}

function attachDrag(elHandle, mode) {
  elHandle.onpointerdown = ev => {
    ev.preventDefault();
    ev.stopPropagation();
    elHandle.setPointerCapture(ev.pointerId);
    const stage = $("tplstage");
    const rect = stage.getBoundingClientRect();

    const onMove = m => {
      const rx = clamp((m.clientX - rect.left) / Math.max(1, rect.width), 0, 1);
      const ry = clamp((m.clientY - rect.top) / Math.max(1, rect.height), 0, 1);
      const xMm = rx * geo.page_w;
      const yMm = ry * geo.page_h;

      if (mode === "left") {
        geo.left = round1(clamp(xMm, 0, geo.page_w - geo.right - 10));
      } else if (mode === "right") {
        geo.right = round1(clamp(geo.page_w - xMm, 0, geo.page_w - geo.left - 10));
      } else if (mode === "top") {
        geo.top = round1(clamp(yMm, 0, geo.page_h - geo.bottom - 10));
        if (geo.first_line < geo.top) geo.first_line = geo.top;
      } else if (mode === "bottom") {
        geo.bottom = round1(clamp(geo.page_h - yMm, 0, geo.page_h - geo.top - 10));
      } else if (mode === "first") {
        geo.first_line = round1(clamp(yMm, 1, geo.page_h - geo.bottom - 2));
      } else if (mode === "space") {
        geo.line_spacing = round1(clamp(yMm - geo.first_line, 2, 60));
      }
      syncInputsFromGeo();
      renderOverlay();
    };

    const onUp = () => {
      elHandle.onpointermove = null;
      elHandle.onpointerup = null;
      elHandle.onpointercancel = null;
    };

    elHandle.onpointermove = onMove;
    elHandle.onpointerup = onUp;
    elHandle.onpointercancel = onUp;
  };
}

async function saveTemplate() {
  const name = $("tplname").value.trim();
  if (!name) {
    setStatus(S.t.tpl_needname, true);
    $("tplname").focus();
    return;
  }
  if (!editingId && !pendingFile) {
    setStatus(S.t.tpl_needfile, true);
    return;
  }
  readGeoFromInputs();
  const btn = $("tplsave");
  btn.disabled = true;
  setStatus(S.t.working);
  try {
    let saved;
    if (pendingFile) {
      const qs = new URLSearchParams({
        name,
        page_w: String(geo.page_w),
        page_h: String(geo.page_h),
        top: String(geo.top),
        right: String(geo.right),
        bottom: String(geo.bottom),
        left: String(geo.left),
        first_line: String(geo.first_line),
        line_spacing: String(geo.line_spacing),
      });
      if (editingId) qs.set("id", editingId);
      saved = await call("template-upload?" + qs.toString(), null, pendingFile);
      bgVersions.set(saved.id, (bgVersions.get(saved.id) || 1) + 1);
    } else {
      saved = await call("template-save", {
        id: editingId,
        name,
        page_mm: [geo.page_w, geo.page_h],
        margins_mm: { top: geo.top, right: geo.right, bottom: geo.bottom, left: geo.left },
        first_line_mm: geo.first_line,
        line_spacing_mm: geo.line_spacing,
      });
    }
    await loadTemplates();
    kept.paper = "template:" + saved.id;
    remember({ sets: kept });
    S.stale = true;
    hooks.sets();
    revokeObjectUrl();
    $("tpld").close();
    if (S.doc) hooks.preview();
    else hooks.draw();
  } catch (e) {
    setStatus(e.message, true);
  } finally {
    btn.disabled = false;
  }
}

async function deleteTemplate() {
  if (!editingId) return;
  const name = $("tplname").value.trim() || editingId;
  if (!confirm(S.t.tpl_delask(name))) return;
  const btn = $("tpldel");
  btn.disabled = true;
  try {
    await call("template-delete", { id: editingId });
    const wasSelected = kept.paper === "template:" + editingId;
    await loadTemplates();
    if (wasSelected) {
      kept.paper = "lined";
      remember({ sets: kept });
      S.stale = true;
    }
    hooks.sets();
    revokeObjectUrl();
    $("tpld").close();
    if (wasSelected) {
      if (S.doc) hooks.preview();
      else hooks.draw();
    }
  } catch (e) {
    setStatus(e.message, true);
  } finally {
    btn.disabled = false;
  }
}

export function initTemplates() {
  const dlg = $("tpld");
  if (!dlg) return;

  $("tplfile").onchange = handleFileChange;

  $("tplpreset").onchange = e => {
    const p = PRESETS[e.target.value];
    if (p) {
      geo.page_w = p[0];
      geo.page_h = p[1];
      syncInputsFromGeo();
      renderOverlay();
    }
  };

  for (const id of ["tplw", "tplh", "tpltop", "tplright", "tplbottom", "tplleft", "tplfirst", "tplspace"]) {
    $(id).oninput = () => {
      readGeoFromInputs();
      renderOverlay();
    };
  }

  attachDrag($("tpl-edge-t"), "top");
  attachDrag($("tpl-edge-r"), "right");
  attachDrag($("tpl-edge-b"), "bottom");
  attachDrag($("tpl-edge-l"), "left");
  attachDrag($("tplh1"), "first");
  attachDrag($("tplh2"), "space");

  $("tplsave").onclick = saveTemplate;
  $("tpldel").onclick = deleteTemplate;
  $("tplclose").onclick = () => { revokeObjectUrl(); dlg.close(); };
  dlg.onclick = e => { if (e.target === dlg) { revokeObjectUrl(); dlg.close(); } };
}
