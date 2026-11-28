// extension/popup/popup.js
document.getElementById("start").addEventListener("click", () => {
  chrome.runtime.sendMessage({
    type: "START_DUBBING",
    targetLang: document.getElementById("lang").value,
    dubEnabled: document.getElementById("dub").checked
  });
});

document.getElementById("stop").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "STOP_DUBBING" });
});
