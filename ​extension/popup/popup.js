const badge = document.getElementById("badge");
const detail = document.getElementById("detail");
const serverUrlInput = document.getElementById("server-url");
const checkServerBtn = document.getElementById("check-server");
const langSelect = document.getElementById("lang");
const voiceSelect = document.getElementById("voice");
const speedSlider = document.getElementById("speed");
const speedLabel = document.getElementById("speed-label");
const dubCheck = document.getElementById("dub");
const syncCheck = document.getElementById("sync-mode");
const dualCheck = document.getElementById("dual");
const fontSlider = document.getElementById("font-size");
const fontLabel = document.getElementById("font-label");
const opacitySlider = document.getElementById("bg-opacity");
const opacityLabel = document.getElementById("opacity-label");
const startBtn = document.getElementById("start");
const stopBtn = document.getElementById("stop");

const DEFAULT_SERVER_URL = "ws://localhost:8000";

const VOICES_BY_LANG = {
  bn: [
    { id: "bn-IN-TanishaaNeural", label: "Indian Bengali — Female (Tanishaa)" },
    { id: "bn-IN-BashkarNeural", label: "Indian Bengali — Male (Bashkar)" },
    { id: "bn-BD-NabanitaNeural", label: "Bangladeshi Bengali — Female (Nabanita)" },
    { id: "bn-BD-PradeepNeural", label: "Bangladeshi Bengali — Male (Pradeep)" },
  ],
  hi: [
    { id: "hi-IN-SwaraNeural", label: "Hindi — Female (Swara)" },
    { id: "hi-IN-MadhurNeural", label: "Hindi — Male (Madhur)" },
  ],
  en: [
    { id: "en-IN-NeerjaNeural", label: "Indian English — Female (Neerja)" },
    { id: "en-IN-PrabhatNeural", label: "Indian English — Male (Prabhat)" },
    { id: "en-US-AriaNeural", label: "US English — Female (Aria)" },
    { id: "en-US-GuyNeural", label: "US English — Male (Guy)" },
  ],
};

const COLORS = {
  Idle: { bg: "#eee", fg: "#333" },
  Connecting: { bg: "#fff3cd", fg: "#856404" },
  Live: { bg: "#d4edda", fg: "#155724" },
  "Server Offline": { bg: "#f8d7da", fg: "#721c24" },
  Error: { bg: "#f8d7da", fg: "#721c24" },
};

function renderStatus(status, msg = "") {
  const style = COLORS[status] || COLORS.Idle;
  badge.textContent = status;
  badge.style.background = style.bg;
  badge.style.color = style.fg;
  detail.textContent = msg;
  startBtn.disabled = status === "Connecting";
}

function populateVoices(lang, preferredVoiceId = null) {
  const options = VOICES_BY_LANG[lang] || VOICES_BY_LANG.en;
  voiceSelect.innerHTML = "";
  for (const v of options) {
    const opt = document.createElement("option");
    opt.value = v.id;
    opt.textContent = v.label;
    voiceSelect.appendChild(opt);
  }
  if (preferredVoiceId && options.some((v) => v.id === preferredVoiceId)) {
    voiceSelect.value = preferredVoiceId;
  }
}

function speedToRateString(speedNum) {
  const pct = Math.round((speedNum - 1) * 100);
  return `${pct >= 0 ? "+" : ""}${pct}%`;
}

function toHealthHttpUrl(rawUrl) {
  let base = (rawUrl || DEFAULT_SERVER_URL).trim().replace(/\/+$/, "");
  if (base.startsWith("wss://")) {
    base = "https://" + base.slice("wss://".length);
  } else if (base.startsWith("ws://")) {
    base = "http://" + base.slice("ws://".length);
  } else if (!base.startsWith("http://") && !base.startsWith("https://")) {
    base = "http://" + base;
  }
  const parsed = new URL(base);
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("URL must use ws://, wss://, http://, or https://");
  }
  parsed.pathname = parsed.pathname.replace(/\/ws\/?$/, "").replace(/\/+$/, "") + "/health";
  parsed.search = "";
  return parsed.toString();
}

function updateLabels() {
  const spd = parseFloat(speedSlider.value);
  speedLabel.textContent = `${spd.toFixed(2)}x (${speedToRateString(spd)})`;
  fontLabel.textContent = `${fontSlider.value}px`;
  opacityLabel.textContent = `${Math.round(parseFloat(opacitySlider.value) * 100)}%`;
}

function toggleDubControls() {
  const disabled = !dubCheck.checked;
  voiceSelect.disabled = disabled;
  speedSlider.disabled = disabled;
}

function pushLiveConfig() {
  const targetLang = langSelect.value;
  const voice = voiceSelect.value;
  const speed = parseFloat(speedSlider.value);
  const rate = speedToRateString(speed);
  const dubEnabled = dubCheck.checked;
  const syncMode = syncCheck.checked;

  chrome.storage.local.set({ targetLang, voice, speed, dubEnabled, syncMode });

  chrome.runtime.sendMessage(
    {
      type: "UPDATE_LIVE_CONFIG",
      targetLang,
      voice,
      rate,
      dubEnabled,
      syncMode,
    },
    (res) => {
      if (chrome.runtime.lastError) return;
      if (res?.live) {
        detail.textContent = "Updated live (takes effect next sentence)";
      }
    }
  );
}

function pushOverlaySettings() {
  const payload = {
    dualCaptions: dualCheck.checked,
    fontSize: parseInt(fontSlider.value, 10),
    bgOpacity: parseFloat(opacitySlider.value),
  };
  chrome.storage.local.set(payload);
  chrome.runtime.sendMessage({ type: "UPDATE_OVERLAY_SETTINGS", ...payload }, () => {
    void chrome.runtime.lastError;
  });
}

langSelect.addEventListener("change", () => {
  populateVoices(langSelect.value);
  pushLiveConfig();
});
voiceSelect.addEventListener("change", pushLiveConfig);
speedSlider.addEventListener("input", updateLabels);
speedSlider.addEventListener("change", pushLiveConfig);
dubCheck.addEventListener("change", () => {
  toggleDubControls();
  pushLiveConfig();
});
syncCheck.addEventListener("change", pushLiveConfig);

dualCheck.addEventListener("change", pushOverlaySettings);
fontSlider.addEventListener("input", () => {
  updateLabels();
  pushOverlaySettings();
});
opacitySlider.addEventListener("input", () => {
  updateLabels();
  pushOverlaySettings();
});

serverUrlInput.addEventListener("change", () => {
  const serverUrl = serverUrlInput.value.trim() || DEFAULT_SERVER_URL;
  chrome.storage.local.set({ serverUrl });
});

checkServerBtn.addEventListener("click", async () => {
  const raw = serverUrlInput.value.trim() || DEFAULT_SERVER_URL;
  chrome.storage.local.set({ serverUrl: raw });
  let healthUrl;
  try {
    healthUrl = toHealthHttpUrl(raw);
  } catch (err) {
    renderStatus("Error", err.message);
    return;
  }

  checkServerBtn.disabled = true;
  detail.textContent = "Checking backend health...";
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 5000);
  try {
    const resp = await fetch(healthUrl, { signal: controller.signal });
    if (!resp.ok) {
      renderStatus("Server Offline", `Health check returned HTTP ${resp.status}`);
      return;
    }
    const data = await resp.json();
    const label = data.status === "ok" ? "Online" : "Degraded";
    detail.textContent = `Server ${label}: model=${data.model}, device=${data.device}`;
  } catch {
    renderStatus("Server Offline", `Cannot reach ${healthUrl}`);
  } finally {
    clearTimeout(timeoutId);
    checkServerBtn.disabled = false;
  }
});

chrome.storage.local.get(
  [
    "serverUrl",
    "targetLang",
    "voice",
    "speed",
    "dubEnabled",
    "syncMode",
    "dualCaptions",
    "fontSize",
    "bgOpacity",
  ],
  (res) => {
    if (chrome.runtime.lastError) return;
    serverUrlInput.value = res.serverUrl || DEFAULT_SERVER_URL;

    const lang = res.targetLang || "bn";
    langSelect.value = lang;
    populateVoices(lang, res.voice);

    if (typeof res.speed === "number") speedSlider.value = String(res.speed);
    if (typeof res.dubEnabled === "boolean") dubCheck.checked = res.dubEnabled;
    if (typeof res.syncMode === "boolean") syncCheck.checked = res.syncMode;
    if (typeof res.dualCaptions === "boolean") dualCheck.checked = res.dualCaptions;
    if (typeof res.fontSize === "number") fontSlider.value = String(res.fontSize);
    if (typeof res.bgOpacity === "number") opacitySlider.value = String(res.bgOpacity);

    updateLabels();
    toggleDubControls();
  }
);

chrome.runtime.sendMessage({ type: "GET_STATUS" }, (res) => {
  if (chrome.runtime.lastError) return;
  if (res) renderStatus(res.status, res.detail);
});

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === "STATUS_UPDATE") {
    renderStatus(msg.status, msg.detail);
  }
});

startBtn.addEventListener("click", () => {
  const serverUrl = serverUrlInput.value.trim() || DEFAULT_SERVER_URL;
  try {
    toHealthHttpUrl(serverUrl);
  } catch (err) {
    renderStatus("Error", err.message);
    return;
  }

  const targetLang = langSelect.value;
  const voice = voiceSelect.value;
  const speed = parseFloat(speedSlider.value);
  const rate = speedToRateString(speed);
  const dubEnabled = dubCheck.checked;
  const syncMode = syncCheck.checked;

  chrome.storage.local.set({ serverUrl, targetLang, voice, speed, dubEnabled, syncMode });

  renderStatus("Connecting", `Connecting to ${serverUrl}...`);
  chrome.runtime.sendMessage(
    { type: "START_DUBBING", serverUrl, targetLang, voice, rate, dubEnabled, syncMode },
    (res) => {
      if (chrome.runtime.lastError) {
        renderStatus("Error", chrome.runtime.lastError.message);
        return;
      }
      if (res && !res.ok) renderStatus("Error", res.error);
    }
  );
});

stopBtn.addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "STOP_DUBBING" }, (res) => {
    if (chrome.runtime.lastError) {
      renderStatus("Error", chrome.runtime.lastError.message);
      return;
    }
    if (res?.ok) {
      renderStatus("Idle", "Stopped");
    } else {
      renderStatus("Error", res?.error || "Stop failed.");
    }
  });
});

document.getElementById("export-srt").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "EXPORT_SRT" }, (res) => {
    if (chrome.runtime.lastError) {
      detail.textContent = chrome.runtime.lastError.message;
      return;
    }
    if (res?.ok) {
      detail.textContent = `Exported ${res.count} subtitle lines (.srt)`;
    } else {
      detail.textContent = res?.error || "Export failed.";
    }
  });
});

document.getElementById("reset-pos").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "RESET_OVERLAY_POS" }, (res) => {
    if (chrome.runtime.lastError) {
      detail.textContent = chrome.runtime.lastError.message;
      return;
    }
    detail.textContent = res?.ok
      ? "Caption position reset."
      : res?.error || "Reset failed.";
  });
});
