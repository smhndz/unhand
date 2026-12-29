// Standalone Vision settings modal (Gemini, OpenAI, Claude, Ollama).
import { $, el, S } from "./state.js";
import { base, call } from "./api.js";

let config = null;
let clearRequested = false;

function setStatus(msg, isError = false) {
  const box = $("vstatus");
  box.textContent = msg || "";
  box.className = isError ? "err" : "vok";
}

function defaults() {
  return (config && config.default_models) || {
    gemini: "gemini-2.5-flash",
    openai: "gpt-4o-mini",
    claude: "claude-sonnet-4-20250514",
    ollama: "qwen2.5vl:7b",
  };
}

function syncFields(providerChanged = false) {
  const t = S.t;
  const prov = $("vprovider").value;
  const defs = defaults();
  const isCloud = prov == "gemini" || prov == "openai" || prov == "claude";
  const isOllama = prov == "ollama";
  const isOpenAI = prov == "openai";

  $("vmodelrow").hidden = !prov;
  $("vrefresh").hidden = !isOllama;
  $("vkeyrow").hidden = !isCloud;
  $("vurlrow").hidden = !(isOllama || isOpenAI);

  if (providerChanged && prov) {
    const cur = $("vmodel").value.trim();
    const knownDefaults = new Set(Object.values(defs));
    if (!cur || knownDefaults.has(cur)) {
      $("vmodel").value = defs[prov] || "";
    }
    clearRequested = false;
    $("vkey").value = "";
  }

  if (isCloud) {
    const info = (config && config.providers && config.providers[prov]) || { has_key: false, hint: "" };
    $("vkeyhint").textContent = clearRequested
      ? t.vision_key_cleared
      : info.has_key
        ? t.vision_key_saved(info.hint)
        : "";
    $("vclear").hidden = !info.has_key || clearRequested;
  }

  if (isOllama) {
    $("vurllabel").textContent = t.vision_ollama_url;
    $("vurl").placeholder = "http://127.0.0.1:11434";
    if (providerChanged || !$("vurl").value) {
      $("vurl").value = (config && config.ollama_url) || "http://127.0.0.1:11434";
    }
  } else if (isOpenAI) {
    $("vurllabel").textContent = t.vision_openai_url;
    $("vurl").placeholder = "https://api.openai.com/v1";
    if (providerChanged) {
      $("vurl").value = (config && config.openai_base_url) || "";
    }
  }
}

export function refreshLabels() {
  if ($("visiond").open) syncFields(false);
}

async function loadConfig() {
  const r = await fetch(base + "/vision-config");
  if (!r.ok) throw new Error(String(r.status));
  config = await r.json();
  clearRequested = false;
  $("vmode").value = config.vision_mode || "auto";
  $("vprovider").value = config.provider || "";
  $("vmodel").value = config.model || (config.provider ? defaults()[config.provider] || "" : "");
  $("vkey").value = "";
  if (config.provider == "ollama") {
    $("vurl").value = config.ollama_url || "http://127.0.0.1:11434";
  } else if (config.provider == "openai") {
    $("vurl").value = config.openai_base_url || "";
  } else {
    $("vurl").value = "";
  }
  syncFields(false);
}

export async function openSettings() {
  setStatus("");
  $("visiond").showModal();
  try {
    await loadConfig();
  } catch (e) {
    setStatus(e.message, true);
  }
}

async function refreshOllamaModels() {
  const btn = $("vrefresh");
  btn.disabled = true;
  setStatus("");
  try {
    const url = $("vurl").value.trim() || "http://127.0.0.1:11434";
    const r = await fetch(base + "/ollama-models?base_url=" + encodeURIComponent(url));
    const data = await r.json().catch(() => ({ error: r.status }));
    if (!r.ok) throw new Error(data.error || String(r.status));
    const models = data.models || [];
    $("ollama-model-list").replaceChildren(...models.map(m => el("option", { value: m })));
    if (models.length && !$("vmodel").value.trim()) $("vmodel").value = models[0];
    setStatus(models.length ? S.t.vision_models_ok(models.length) : S.t.vision_models_none, !models.length);
  } catch (e) {
    setStatus(e.message, true);
  } finally {
    btn.disabled = false;
  }
}

async function testConnection() {
  const btn = $("vtest");
  btn.disabled = true;
  setStatus(S.t.vision_testing);
  try {
    const prov = $("vprovider").value;
    const payload = {
      provider: prov,
      model: $("vmodel").value.trim(),
    };
    const key = $("vkey").value.trim();
    if (key) payload.api_key = key;
    if (prov == "ollama") payload.ollama_url = $("vurl").value.trim();
    if (prov == "openai" && $("vurl").value.trim()) payload.openai_base_url = $("vurl").value.trim();
    const res = await call("vision-test", payload);
    setStatus(S.t.vision_ok(res.provider, res.model));
  } catch (e) {
    setStatus(e.message, true);
  } finally {
    btn.disabled = false;
  }
}

async function saveConfig() {
  const btn = $("vsave");
  btn.disabled = true;
  setStatus("");
  try {
    const prov = $("vprovider").value;
    const payload = {
      vision_mode: $("vmode").value,
      vision_provider: prov,
      vision_model: $("vmodel").value.trim(),
    };
    if (prov == "ollama") {
      payload.ollama_url = $("vurl").value.trim() || "http://127.0.0.1:11434";
    } else if (prov == "openai") {
      payload.openai_base_url = $("vurl").value.trim();
    }
    if (prov == "gemini" || prov == "openai" || prov == "claude") {
      if (clearRequested) {
        payload.clear_key = true;
      } else if ($("vkey").value.trim()) {
        payload.api_key = $("vkey").value.trim();
      }
    }
    config = await call("vision-config", payload);
    clearRequested = false;
    $("vkey").value = "";
    syncFields(false);
    setStatus(S.t.vision_saved);
  } catch (e) {
    setStatus(e.message, true);
  } finally {
    btn.disabled = false;
  }
}

export function initSettings() {
  $("visionbtn").onclick = openSettings;
  $("vclose").onclick = () => $("visiond").close();
  $("visiond").onclick = e => { if (e.target == $("visiond")) $("visiond").close(); };
  $("vprovider").onchange = () => { setStatus(""); syncFields(true); };
  $("vclear").onclick = () => {
    clearRequested = true;
    $("vkey").value = "";
    syncFields(false);
  };
  $("vrefresh").onclick = refreshOllamaModels;
  $("vtest").onclick = testConnection;
  $("vsave").onclick = saveConfig;
}
