let memActiveTabId = null;
let memCurrentStatus = { status: "Idle", detail: "" };
let lifecycleLock = Promise.resolve();

function runSerialized(fn) {
  const next = lifecycleLock.then(fn, fn);
  lifecycleLock = next.catch(() => {});
  return next;
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function speedToRateString(speedNum) {
  const safe = typeof speedNum === "number" ? speedNum : 1.1;
  const pct = Math.round((safe - 1) * 100);
  return `${pct >= 0 ? "+" : ""}${pct}%`;
}

function isCapturableUrl(url) {
  if (!url) return false;
  const blocked = [
    "chrome://",
    "chrome-extension://",
    "edge://",
    "about:",
    "https://chrome.google.com/webstore",
    "https://chromewebstore.google.com",
  ];
  return !blocked.some((prefix) => url.startsWith(prefix));
}

async function getSessionState() {
  if (chrome.storage?.session) {
    const data = await chrome.storage.session.get(["activeTabId", "currentStatus"]);
    const activeTabId = typeof data.activeTabId === "number" ? data.activeTabId : null;
    const currentStatus = data.currentStatus || { status: "Idle", detail: "" };
    memActiveTabId = activeTabId;
    memCurrentStatus = currentStatus;
    return { activeTabId, currentStatus };
  }
  return { activeTabId: memActiveTabId, currentStatus: memCurrentStatus };
}

async function setSessionState(updates) {
  if ("activeTabId" in updates) memActiveTabId = updates.activeTabId;
  if ("currentStatus" in updates) memCurrentStatus = updates.currentStatus;
  if (chrome.storage?.session) {
    await chrome.storage.session.set(updates);
  }
}

function sendMessageAsync(payload) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage(payload, (res) => {
      const err = chrome.runtime.lastError;
      if (err) {
        reject(new Error(err.message));
      } else {
        resolve(res);
      }
    });
  });
}

async function sendToOffscreenWithRetry(payload, retries = 8, delayMs = 120) {
  let lastErr = null;
  for (let i = 0; i < retries; i++) {
    try {
      return await sendMessageAsync(payload);
    } catch (err) {
      lastErr = err;
      await delay(delayMs);
    }
  }
  throw lastErr || new Error("Offscreen document did not respond.");
}

async function ensureOffscreenDocument() {
  const existing = await chrome.offscreen.hasDocument();
  if (!existing) {
    await chrome.offscreen.createDocument({
      url: "offscreen.html",
      reasons: ["USER_MEDIA", "AUDIO_PLAYBACK"],
      justification:
        "Capture tab audio for local AI translation and play dubbed audio.",
    });
  }
}

async function getTargetTabId() {
  const { activeTabId } = await getSessionState();
  if (activeTabId !== null) return activeTabId;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab?.id ?? null;
}

function sendToast(tabId, text) {
  if (tabId !== null) {
    chrome.tabs.sendMessage(tabId, { type: "SHOW_TOAST", text }).catch(() => {});
  }
}

async function stopAndCleanupUnlocked() {
  const { activeTabId } = await getSessionState();
  const hasDoc = await chrome.offscreen.hasDocument();
  if (hasDoc) {
    try {
      await Promise.race([
        sendMessageAsync({ type: "OFFSCREEN_STOP" }),
        delay(500),
      ]);
    } catch {
      // Offscreen document may already be closing
    }
    await chrome.offscreen.closeDocument().catch(() => {});
  }
  if (activeTabId !== null) {
    chrome.tabs
      .sendMessage(activeTabId, { type: "SYNC_VIDEO", action: "resume" })
      .catch(() => {});
    chrome.tabs.sendMessage(activeTabId, { type: "CLEAR_CAPTION" }).catch(() => {});
  }
  await setSessionState({
    activeTabId: null,
    currentStatus: { status: "Idle", detail: "" },
  });
}

async function startDubbingOnActiveTabUnlocked(options) {
  await stopAndCleanupUnlocked();

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) throw new Error("No active tab found.");
  if (!isCapturableUrl(tab.url)) {
    throw new Error("Cannot capture audio on restricted browser pages.");
  }

  const streamId = await chrome.tabCapture.getMediaStreamId({
    targetTabId: tab.id,
  });

  await setSessionState({
    activeTabId: tab.id,
    currentStatus: { status: "Connecting", detail: "Starting capture..." },
  });

  await ensureOffscreenDocument();
  await sendToOffscreenWithRetry({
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

chrome.tabs.onRemoved.addListener((tabId) => {
  runSerialized(async () => {
    const { activeTabId } = await getSessionState();
    if (tabId === activeTabId) {
      await stopAndCleanupUnlocked();
    }
  });
});

chrome.commands.onCommand.addListener((command) => {
  if (command === "toggle-dubbing") {
    runSerialized(async () => {
      const { activeTabId, currentStatus } = await getSessionState();
      if (
        activeTabId !== null &&
        (currentStatus.status === "Live" || currentStatus.status === "Connecting")
      ) {
        await stopAndCleanupUnlocked();
        sendToast(activeTabId, "Polyglot Player: Stopped");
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
          await startDubbingOnActiveTabUnlocked({
            serverUrl: saved.serverUrl || "ws://localhost:8000",
            targetLang: saved.targetLang || "bn",
            voice: saved.voice || "",
            rate: speedToRateString(saved.speed),
            dubEnabled: typeof saved.dubEnabled === "boolean" ? saved.dubEnabled : true,
            syncMode: Boolean(saved.syncMode),
          });
          const state = await getSessionState();
          sendToast(state.activeTabId, "Polyglot Player: Starting...");
        } catch (err) {
          await setSessionState({
            currentStatus: { status: "Error", detail: err.message },
          });
          const tabId = await getTargetTabId();
          sendToast(tabId, `Error: ${err.message}`);
        }
      }
    });
  } else if (command === "toggle-dual-captions") {
    (async () => {
      const tabId = await getTargetTabId();
      const { dualCaptions } = await chrome.storage.local.get(["dualCaptions"]);
      const nextVal = typeof dualCaptions === "boolean" ? !dualCaptions : false;
      await chrome.storage.local.set({ dualCaptions: nextVal });
      if (tabId !== null) {
        chrome.tabs
          .sendMessage(tabId, {
            type: "UPDATE_OVERLAY_SETTINGS",
            dualCaptions: nextVal,
          })
          .catch(() => {});
        sendToast(tabId, `Dual Captions: ${nextVal ? "ON" : "OFF"}`);
      }
    })();
  } else if (command === "export-srt") {
    (async () => {
      const tabId = await getTargetTabId();
      if (tabId !== null) {
        chrome.tabs.sendMessage(tabId, { type: "EXPORT_SRT" }, (res) => {
          if (chrome.runtime.lastError) return;
          sendToast(
            tabId,
            res?.ok
              ? `Exported ${res.count} subtitle lines (.srt)`
              : res?.error || "No captions yet"
          );
        });
      }
    })();
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === "START_DUBBING") {
    runSerialized(() => startDubbingOnActiveTabUnlocked(msg))
      .then(() => sendResponse({ ok: true }))
      .catch(async (err) => {
        await setSessionState({
          currentStatus: { status: "Error", detail: err.message },
        });
        sendResponse({ ok: false, error: err.message });
      });
    return true;
  }

  if (msg.type === "STOP_DUBBING") {
    runSerialized(() => stopAndCleanupUnlocked())
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === "UPDATE_LIVE_CONFIG") {
    (async () => {
      const hasDoc = await chrome.offscreen.hasDocument();
      if (!hasDoc) {
        sendResponse({ ok: true, live: false });
        return;
      }
      try {
        const res = await sendMessageAsync({
          type: "OFFSCREEN_UPDATE_CONFIG",
          targetLang: msg.targetLang,
          voice: msg.voice,
          rate: msg.rate,
          dubEnabled: msg.dubEnabled,
          syncMode: msg.syncMode,
        });
        sendResponse({ ok: true, live: Boolean(res?.sent) });
      } catch {
        sendResponse({ ok: true, live: false });
      }
    })();
    return true;
  }

  if (msg.type === "SYNC_VIDEO") {
    getSessionState().then(({ activeTabId }) => {
      if (activeTabId !== null) {
        chrome.tabs
          .sendMessage(activeTabId, { type: "SYNC_VIDEO", action: msg.action })
          .catch(() => {});
      }
    });
    return false;
  }

  if (msg.type === "GET_STATUS") {
    getSessionState().then(({ currentStatus }) => sendResponse(currentStatus));
    return true;
  }

  if (msg.type === "STATUS_UPDATE") {
    const nextStatus = { status: msg.status, detail: msg.detail || "" };
    setSessionState({ currentStatus: nextStatus }).then(async () => {
      if (msg.status === "Server Offline" || msg.status === "Error") {
        const { activeTabId } = await getSessionState();
        if (activeTabId !== null) {
          chrome.tabs
            .sendMessage(activeTabId, { type: "SYNC_VIDEO", action: "resume" })
            .catch(() => {});
          chrome.tabs
            .sendMessage(activeTabId, { type: "CLEAR_CAPTION" })
            .catch(() => {});
        }
      }
    });
    return false;
  }

  if (msg.type === "NEW_CAPTION") {
    getSessionState().then(({ activeTabId }) => {
      if (activeTabId !== null) {
        chrome.tabs
          .sendMessage(activeTabId, {
            type: "RENDER_CAPTION",
            original: msg.original,
            caption: msg.caption,
          })
          .catch(() => {});
      }
    });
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

  return false;
});
