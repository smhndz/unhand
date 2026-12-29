// Shared DOM helpers, persisted settings, mutable app state, and cross-module hooks.
import { T, INKS, FIRST } from "./i18n.js";

export const SAVED = window.__SAVED__ || {};
export const $ = id => document.getElementById(id);
export const el = (t, o = {}, ...k) => {
  const e = Object.assign(document.createElement(t), o);
  e.append(...k);
  return e;
};
export const svg = (k, o = {}, ...c) => {
  const e = document.createElementNS("http://www.w3.org/2000/svg", k);
  for (const q in o) e.setAttribute(q, o[q]);
  e.append(...c);
  return e;
};

export const ruler = document.createElement("canvas").getContext("2d");
ruler.font = "20px 'Segoe UI',Tahoma,sans-serif";

export const kept = SAVED.sets || {};
export const val = x => kept[x] || FIRST[x];
export const PLAIN = () => ({ c: null, t: 0, d: 0 }); // t: thickness, d: darkness, both from -3 to 3

const initialLang = SAVED.lang == "ar" ? "ar" : "en";

export const S = {
  L: initialLang,
  t: T[initialLang],
  view: "",
  hand: "",
  state: { hands: [] },
  templates: [],
  // document & writing state
  doc: null,
  changes: new Map(),
  past: [],
  ahead: [],
  sel: new Set(),
  multi: false,
  aim: false,
  ink: INKS.blue,
  stale: true,
  writes: false,
  paper: "",
  paperhand: "",
  savedas: "",
  savetimer: 0,
  // pen / live typing state
  pen: false,
  spare: null,
  style: PLAIN(),
  drawing: null,
  burst: { at: 0 },
  goal: null,
  last: [0, 0],
  quietly: 0,
  drawfor: "",
  away: null,
  wanted: null,
  pulling: null,
  previewing: null,
  dressing: null,
  slow: false,
  extracting: 0,
  // hands / practice state
  addTo: "",
  need: null,
  fresh: false,
  back: false,
  // diagram editor state
  D: {
    items: [],
    sel: new Set(),
    mode: null,
    from: null,
    wide: 1,
    past: [],
    ahead: [],
    at: null,
    old: null,
    pic: null,
    els: new Map(),
    view: [0, 0, 1000, 560],
    edit: null,
    was: "",
  },
  // broadcast channel
  windows: "BroadcastChannel" in window ? new BroadcastChannel("unhand") : null,
  me: Math.random(),
  // footer / activity log state
  news: { now: null, steps: [], agent: false },
  clock: 0,
};

// Cross-module extension & callback registry populated by main.js
export const hooks = {};
