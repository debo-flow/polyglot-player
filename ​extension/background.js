let activeTabId = null;

async function ensureOffscreenDocument() {
  const existing = await chrome.offscreen.hasDocument();
  if (!existing) {
    await chrome.offscreen.createDocument({
      url: "offscreen.html",
      reasons: ["USER_MEDIA", "AUDIO_PLAYBACK"],
      justification: "Capture tab audio for local AI translation and play dubbed audio."
    });
  }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "START_DUBBING") {
    (async () => {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      activeTabId = tab.id;
      const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: activeTabId });

      await ensureOffscreenDocument();
      chrome.runtime.sendMessage({
        type: "OFFSCREEN_START",
        streamId,
        targetLang: msg.targetLang,
        dubEnabled: msg.dubEnabled
      });
      sendResponse({ ok: true });
    })();
    return true;
  }

  if (msg.type === "STOP_DUBBING") {
    chrome.runtime.sendMessage({ type: "OFFSCREEN_STOP" });
    if (activeTabId) {
      chrome.tabs.sendMessage(activeTabId, { type: "CLEAR_CAPTION" });
    }
    sendResponse({ ok: true });
  }

  if (msg.type === "NEW_CAPTION" && activeTabId) {
    chrome.tabs.sendMessage(activeTabId, { type: "RENDER_CAPTION", text: msg.text });
  }
});
