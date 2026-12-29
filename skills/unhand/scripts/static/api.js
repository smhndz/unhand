// HTTP API client, error translation, and asset helpers.
import { $, S } from "./state.js";
import { ltr } from "./i18n.js";

export class Bad extends Error {}

export const base = location.pathname.replace(/\/$/, "");

export function said(e) {
  const t = S.t;
  const m = e.error + "";
  return m == "missing" ? t.e_missing(ltr(e.letters.join("  ")))
    : m == "no lines" ? t.e_nolines
    : m == "not a drawing" ? t.e_nodrawing
    : m == "not a picture" ? t.e_nopicture
    : m == "exists" ? t.e_exists
    : m == "not a photo" ? t.e_photo
    : m == "busy" ? t.e_busy
    : m.startsWith("the name") ? t.e_name
    : m == "too big" ? t.e_big
    : m == "old preview" ? t.e_old
    : m == "formula" ? t.e_formula(ltr(e.detail))
    : m == "no agent" ? t.e_noagent
    : m == "bad file" ? t.e_file
    : m == "empty file" ? t.e_empty
    : m == "other file" ? t.e_other
    : m.startsWith("no handwriting") ? t.e_nohand
    : m == "no such document" ? t.e_nodoc
    : m;
}

export async function call(act, body, raw) {
  let r;
  try {
    r = await fetch(base + "/" + act, { method: "POST", body: raw || JSON.stringify(body || {}) });
  } catch {
    $("lost").textContent = S.t.gone;
    $("lost").hidden = false;
    throw new Bad(S.t.gone);
  }
  if ($("lost").textContent != S.t.twopages) $("lost").hidden = true;
  if (!r.ok) {
    const e = await r.json().catch(() => ({ error: r.status }));
    throw Object.assign(new Bad(said(e)), { letters: e.letters });
  }
  return act == "pdf" || act == "picture" ? r.blob() : r.json();
}

export async function trying(box, fn, ...btns) {
  $(box).textContent = "";
  $(box).className = "err";
  btns.forEach(b => b.disabled = true);
  try {
    return await fn();
  } catch (e) {
    $(box).textContent = e.message;
    $(box).scrollIntoView({ block: "nearest" });
    if (!(e instanceof Bad)) console.error(e);
  } finally {
    btns.forEach(b => b.disabled = false);
  }
}

// kept by the program: the browser forgets them, because the address changes every time
export const remember = x => call("keep", x).catch(() => {});

export const ready = src => {
  const i = new Image();
  i.src = src;
  return i.decode().catch(() => {});
};

export const newid = () => [...crypto.getRandomValues(new Uint8Array(6))].map(x => x.toString(16).padStart(2, "0")).join("");
