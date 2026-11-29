let activeTabId = null;
let currentStatus = { status: "Idle", detail: "" };

async function ensureOffscreenDocument() {
  const existing = await chrome.offscreen.hasDocument();
  if (!existing) {
    await chrome.offscreen.createDocument({
      url: "offscreen.html",
      reasons: ["USER_MEDIA", "AUDIO_PLAYBACK"],
      justification: "Capture tab audio for local AI translation and play dubbed audio.",
    });
  }
}

async function getTargetTabId() {
  if (activeTabId !== null) return activeTabId;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab?.id ?? null;
}

async function stopAndCleanup() {
  const hasDoc = await chrome.offscreen.hasDocument();
  if (hasDoc) {
    chrome.runtime.sendMessage({ type: "OFFSCREEN_STOP" }).catch(() => {});
    await chrome.offscreen.closeDocument().catch(() => {});
  }
  if (activeTabId !== null) {
    chrome.tabs.sendMessage(activeTabId, { type: "CLEAR_CAPTION" }).catch(() => {});
    activeTabId = null;
  }
  currentStatus = { status: "Idle", detail: "" };
}

chrome.tabs.onRemoved.addListener((tabId) => {
  if (tabId === activeTabId) {
    stopAndCleanup();
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "START_DUBBING") {
    (async () => {
      try {
        await stopAndCleanup();
        const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
        if (!tab?.id) throw new Error("No active tab found.");
        activeTabId = tab.id;

        const streamId = await chrome.tabCapture.getMediaStreamId({
          targetTabId: activeTabId,
        });

        await ensureOffscreenDocument();
        chrome.runtime.sendMessage({
          type: "OFFSCREEN_START",
          streamId,
          serverUrl: msg.serverUrl,
          targetLang: msg.targetLang,
          voice: msg.voice,
          rate: msg.rate,
          dubEnabled: msg.dubEnabled,
        });
        sendResponse({ ok: true });
      } catch (err) {
        currentStatus = { status: "Error", detail: err.message };
        sendResponse({ ok: false, error: err.message });
      }
    })();
    return true;
  }

  if (msg.type === "STOP_DUBBING") {
    stopAndCleanup().then(() => sendResponse({ ok: true }));
    return true;
  }

  if (msg.type === "GET_STATUS") {
    sendResponse(currentStatus);
    return false;
  }

  if (msg.type === "STATUS_UPDATE") {
    currentStatus = { status: msg.status, detail: msg.detail || "" };
    if (msg.status === "Server Offline" || msg.status === "Error") {
      if (activeTabId !== null) {
        chrome.tabs.sendMessage(activeTabId, { type: "CLEAR_CAPTION" }).catch(() => {});
      }
    }
    return false;
  }

  if (msg.type === "NEW_CAPTION" && activeTabId !== null) {
    chrome.tabs
      .sendMessage(activeTabId, {
        type: "RENDER_CAPTION",
        original: msg.original,
        caption: msg.caption,
      })
      .catch(() => {});
    return false;
  }

  if (
    msg.type === "UPDATE_OVERLAY_SETTINGS" ||
    msg.type === "RESET_OVERLAY_POS" ||
    msg.type === "EXPORT_SRT"
  ) {
    (async () => {
      const tabId = await getTargetTabId();
      if (!tabId) {
        sendResponse({ ok: false, error: "No active tab found." });
        return;
      }
      chrome.tabs.sendMessage(tabId, msg, (res) => {
        if (chrome.runtime.lastError) {
          sendResponse({ ok: false, error: "Reload the video tab to connect." });
        } else {
          sendResponse(res || { ok: true });
        }
      });
    })();
    return true;
  }
});
