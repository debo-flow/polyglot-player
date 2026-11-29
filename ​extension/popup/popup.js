const badge = document.getElementById("badge");
const detail = document.getElementById("detail");
const langSelect = document.getElementById("lang");
const voiceSelect = document.getElementById("voice");
const speedSlider = document.getElementById("speed");
const speedLabel = document.getElementById("speed-label");
const dubCheck = document.getElementById("dub");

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

function updateSpeedLabel() {
  const val = parseFloat(speedSlider.value);
  speedLabel.textContent = `${val.toFixed(2)}x (${speedToRateString(val)})`;
}

function toggleDubControls() {
  const disabled = !dubCheck.checked;
  voiceSelect.disabled = disabled;
  speedSlider.disabled = disabled;
}

langSelect.addEventListener("change", () => {
  populateVoices(langSelect.value);
});

speedSlider.addEventListener("input", updateSpeedLabel);
dubCheck.addEventListener("change", toggleDubControls);

// Restore saved preferences on popup open
chrome.storage.local.get(["targetLang", "voice", "speed", "dubEnabled"], (res) => {
  const lang = res.targetLang || "bn";
  langSelect.value = lang;
  populateVoices(lang, res.voice);

  if (typeof res.speed === "number") {
    speedSlider.value = String(res.speed);
  }
  updateSpeedLabel();

  if (typeof res.dubEnabled === "boolean") {
    dubCheck.checked = res.dubEnabled;
  }
  toggleDubControls();
});

chrome.runtime.sendMessage({ type: "GET_STATUS" }, (res) => {
  if (res) renderStatus(res.status, res.detail);
});

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === "STATUS_UPDATE") {
    renderStatus(msg.status, msg.detail);
  }
});

document.getElementById("start").addEventListener("click", () => {
  const targetLang = langSelect.value;
  const voice = voiceSelect.value;
  const speed = parseFloat(speedSlider.value);
  const rate = speedToRateString(speed);
  const dubEnabled = dubCheck.checked;

  chrome.storage.local.set({ targetLang, voice, speed, dubEnabled });

  renderStatus("Connecting", "Starting capture...");
  chrome.runtime.sendMessage(
    { type: "START_DUBBING", targetLang, voice, rate, dubEnabled },
    (res) => {
      if (res && !res.ok) renderStatus("Error", res.error);
    }
  );
});

document.getElementById("stop").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "STOP_DUBBING" }, () => {
    renderStatus("Idle", "Stopped");
  });
});
