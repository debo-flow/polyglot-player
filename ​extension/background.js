let activeTabId = null;
let currentStatus = { status: "Idle", detail: "" };

function speedToRateString(speedNum) {
  const safe = typeof speedNum === "number" ? speedNum : 1.1;
  const pct = Math.round((safe - 1) * 100);
  return `${pct >= 0 ? "+" : ""}${pct}%`;
}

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

function sendToast(tabId, text) {
  if (tabId !== null) {
    chrome.tabs.sendMessage(tabId, { type: "SHOW_TOAST", text }).catch(() => {});
  }
}

async function startDubbingOnActiveTab(options) {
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
    serverUrl: options.serverUrl || "ws://localhost:8000",
    targetLang: options.targetLang || "bn",
    voice: options.voice || "",
    rate: options.rate || "+10%",
    dubEnabled: typeof options.dubEnabled === "boolean" ? options.dubEnabled : true,
    syncMode: Boolean(options.syncMode),
  });
}

async function stopAndCleanup() {
  const prevTabId = activeTabId;
  const hasDoc = await chrome.offscreen.hasDocument();
  if (hasDoc) {
    chrome.runtime.sendMessage({ type: "OFFSCREEN_STOP" }).catch(() => {});
    await chrome.offscreen.closeDocument().catch(() => {});
  }
  if (prevTabId !== null) {
    chrome.tabs.sendMessage(prevTabId, { type: "SYNC_VIDEO", action: "resume" }).catch(() => {});
    chrome.tabs.sendMessage(prevTabId, { type: "CLEAR_CAPTION" }).catch(() => {});
    activeTabId = null;
  }
  currentStatus = { status: "Idle", detail: "" };
}

chrome.tabs.onRemoved.addListener((tabId) => {
  if (tabId === activeTabId) {
    stopAndCleanup();
  }
});

// Global Keyboard Shortcuts
chrome.commands.onCommand.addListener(async (command) => {
  if (command === "toggle-dubbing") {
    if (activeTabId !== null && (currentStatus.status === "Live" || currentStatus.status === "Connecting")) {
      const tabId = activeTabId;
      await stopAndCleanup();
      sendToast(tabId, "Polyglot Player: Stopped");
    } else {
      const saved = await chrome.storage.local.get([
        "serverUrl",
        "targetLang",
        "voice",
        "speed",
        "dubEnabled",
        "syncMode",
      ]);
      try {
        await startDubbingOnActiveTab({
          serverUrl: saved.serverUrl || "ws://localhost:8000",
          targetLang: saved.targetLang || "bn",
          voice: saved.voice || "",
          rate: speedToRateString(saved.speed),
          dubEnabled: typeof saved.dubEnabled === "boolean" ? saved.dubEnabled : true,
          syncMode: Boolean(saved.syncMode),
        });
        sendToast(activeTabId, "Polyglot Player: Starting...");
      } catch (err) {
        currentStatus = { status: "Error", detail: err.message };
      }
    }
  } else if (command === "toggle-dual-captions") {
    const tabId = await getTargetTabId();
    const { dualCaptions } = await chrome.storage.local.get(["dualCaptions"]);
    const nextVal = typeof dualCaptions === "boolean" ? !dualCaptions : false;
    await chrome.storage.local.set({ dualCaptions: nextVal });
    if (tabId !== null) {
      chrome.tabs
        .sendMessage(tabId, { type: "UPDATE_OVERLAY_SETTINGS", dualCaptions: nextVal })
        .catch(() => {});
      sendToast(tabId, `Dual Captions: ${nextVal ? "ON" : "OFF"}`);
    }
  } else if (command === "export-srt") {
    const tabId = await getTargetTabId();
    if (tabId !== null) {
      chrome.tabs.sendMessage(tabId, { type: "EXPORT_SRT" }, (res) => {
        if (chrome.runtime.lastError) return;
        sendToast(tabId, res?.ok ? `Exported ${res.count} subtitle lines (.srt)` : res?.error || "No captions yet");
      });
    }
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "START_DUBBING") {
    startDubbingOnActiveTab(msg)
      .then(() => sendResponse({ ok: true }))
      .catch((err) => {
        currentStatus = { status: "Error", detail: err.message };
        sendResponse({ ok: false, error: err.message });
      });
    return true;
  }

  if (msg.type === "STOP_DUBBING") {
    stopAndCleanup().then(() => sendResponse({ ok: true }));
    return true;
  }

  if (msg.type === "UPDATE_LIVE_CONFIG") {
    (async () => {
      const hasDoc = await chrome.offscreen.hasDocument();
      if (hasDoc) {
        chrome.runtime.sendMessage({
          type: "OFFSCREEN_UPDATE_CONFIG",
          targetLang: msg.targetLang,
          voice: msg.voice,
          rate: msg.rate,
          dubEnabled: msg.dubEnabled,
          syncMode: msg.syncMode,
        }).catch(() => {});
      }
      sendResponse({ ok: true, live: hasDoc });
    })();
    return true;
  }

  if (msg.type === "SYNC_VIDEO" && activeTabId !== null) {
    chrome.tabs
      .sendMessage(activeTabId, { type: "SYNC_VIDEO", action: msg.action })
      .catch(() => {});
    return false;
  }

  if (msg.type === "GET_STATUS") {
    sendResponse(currentStatus);
    return false;
  }

  if (msg.type === "STATUS_UPDATE") {
    currentStatus = { status: msg.status, detail: msg.detail || "" };
    if (msg.status === "Server Offline" || msg.status === "Error") {
      if (activeTabId !== null) {
        chrome.tabs.sendMessage(activeTabId, { type: "SYNC_VIDEO", action: "resume" }).catch(() => {});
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
