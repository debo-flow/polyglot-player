// extension/popup/popup.js
const badge = document.getElementById("badge");
const detail = document.getElementById("detail");
const langSelect = document.getElementById("lang");
const dubCheck = document.getElementById("dub");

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

// Restore saved preferences and current status on popup open
chrome.storage.local.get(["targetLang", "dubEnabled"], (res) => {
  if (res.targetLang) langSelect.value = res.targetLang;
  if (typeof res.dubEnabled === "boolean") dubCheck.checked = res.dubEnabled;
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
  const dubEnabled = dubCheck.checked;
  chrome.storage.local.set({ targetLang, dubEnabled });

  renderStatus("Connecting", "Starting capture...");
  chrome.runtime.sendMessage(
    { type: "START_DUBBING", targetLang, dubEnabled },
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
