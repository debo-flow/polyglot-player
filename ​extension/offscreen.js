let ws = null;
let audioCtx = null;
let mediaStream = null;
let workletNode = null;
let tabGainNode = null;
let currentAudio = null;
const audioQueue = [];
let isPlayingDub = false;
let manualStop = false;
let syncModeEnabled = false;
let videoPausedBySync = false;

const MAX_AUDIO_QUEUE = 5;

function reportStatus(status, detail = "") {
  chrome.runtime.sendMessage({ type: "STATUS_UPDATE", status, detail });
}

function requestVideoSync(action) {
  if (action === "pause" && !videoPausedBySync) {
    videoPausedBySync = true;
    chrome.runtime.sendMessage({ type: "SYNC_VIDEO", action: "pause" });
  } else if (action === "resume" && videoPausedBySync) {
    videoPausedBySync = false;
    chrome.runtime.sendMessage({ type: "SYNC_VIDEO", action: "resume" });
  }
}

function buildWebSocketUrl(rawUrl, params) {
  let base = (rawUrl || "ws://localhost:8000").trim().replace(/\/+$/, "");
  if (base.startsWith("https://")) {
    base = "wss://" + base.slice("https://".length);
  } else if (base.startsWith("http://")) {
    base = "ws://" + base.slice("http://".length);
  } else if (!base.startsWith("ws://") && !base.startsWith("wss://")) {
    base = "ws://" + base;
  }
  if (!base.endsWith("/ws")) {
    base += "/ws";
  }
  return `${base}?${params.toString()}`;
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === "OFFSCREEN_START") {
    startCapture(
      msg.streamId,
      msg.serverUrl,
      msg.targetLang,
      msg.voice,
      msg.rate,
      msg.dubEnabled,
      msg.syncMode
    ).catch((err) => {
      reportStatus("Error", err.message || "Audio capture failed");
      cleanup();
    });
  } else if (msg.type === "OFFSCREEN_UPDATE_CONFIG") {
    if (typeof msg.syncMode === "boolean") {
      syncModeEnabled = msg.syncMode;
      if (!syncModeEnabled) requestVideoSync("resume");
    }
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(
        JSON.stringify({
          type: "config",
          target: msg.targetLang,
          voice: msg.voice,
          rate: msg.rate,
          dub: msg.dubEnabled,
        })
      );
    }
  } else if (msg.type === "OFFSCREEN_STOP") {
    manualStop = true;
    cleanup();
    reportStatus("Idle", "Stopped");
  }
});

async function startCapture(
  streamId,
  serverUrl,
  targetLang,
  voice,
  rate,
  dubEnabled,
  syncMode
) {
  cleanup();
  manualStop = false;
  syncModeEnabled = Boolean(syncMode);
  reportStatus("Connecting", "Connecting to backend...");

  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: "tab",
        chromeMediaSourceId: streamId,
      },
    },
    video: false,
  });

  audioCtx = new AudioContext({ sampleRate: 16000 });
  const source = audioCtx.createMediaStreamSource(mediaStream);

  tabGainNode = audioCtx.createGain();
  tabGainNode.gain.value = 1.0;
  source.connect(tabGainNode);
  tabGainNode.connect(audioCtx.destination);

  await audioCtx.audioWorklet.addModule("pcm-processor.js");
  workletNode = new AudioWorkletNode(audioCtx, "pcm-processor");
  source.connect(workletNode);

  const params = new URLSearchParams({
    target: targetLang || "bn",
    dub: String(Boolean(dubEnabled)),
    voice: voice || "",
    rate: rate || "+10%",
  });

  const wsUrl = buildWebSocketUrl(serverUrl, params);
  ws = new WebSocket(wsUrl);

  ws.onopen = () => {
    reportStatus("Live", "Streaming audio");
  };

  ws.onerror = () => {
    reportStatus("Server Offline", `Cannot reach ${serverUrl || "ws://localhost:8000"}`);
  };

  ws.onclose = () => {
    if (!manualStop) {
      reportStatus("Server Offline", "Connection closed");
    }
    cleanup();
  };

  workletNode.port.onmessage = (event) => {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(event.data);
    }
  };

  ws.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      if (data.caption || data.original) {
        chrome.runtime.sendMessage({
          type: "NEW_CAPTION",
          original: data.original || "",
          caption: data.caption || "",
        });
      }
      if (data.audio_b64) {
        if (audioQueue.length >= MAX_AUDIO_QUEUE) {
          audioQueue.shift();
        }
        audioQueue.push(`data:audio/mp3;base64,${data.audio_b64}`);
        playNextDub();
      }
    } catch (err) {
      console.error("Failed to parse server message:", err);
    }
  };
}

function playNextDub() {
  if (isPlayingDub || audioQueue.length === 0) return;
  isPlayingDub = true;

  if (tabGainNode && audioCtx) {
    tabGainNode.gain.setTargetAtTime(0.15, audioCtx.currentTime, 0.1);
  }

  const nextSrc = audioQueue.shift();
  currentAudio = new Audio(nextSrc);
  currentAudio.preservesPitch = true;

  // Smart Sync: if another dubbed sentence is already waiting, pause video briefly to catch up
  if (syncModeEnabled && audioQueue.length >= 1) {
    requestVideoSync("pause");
  }

  // Adaptive catch-up speed
  if (audioQueue.length >= 3) {
    currentAudio.playbackRate = 1.3;
  } else if (audioQueue.length >= 1) {
    currentAudio.playbackRate = 1.15;
  } else {
    currentAudio.playbackRate = 1.0;
  }

  const onDone = () => {
    isPlayingDub = false;
    currentAudio = null;
    if (audioQueue.length === 0) {
      requestVideoSync("resume");
      if (tabGainNode && audioCtx) {
        tabGainNode.gain.setTargetAtTime(1.0, audioCtx.currentTime, 0.2);
      }
    }
    playNextDub();
  };

  currentAudio.onended = onDone;
  currentAudio.onerror = onDone;
  currentAudio.play().catch(onDone);
}

function cleanup() {
  requestVideoSync("resume");
  if (ws) {
    ws.onopen = ws.onmessage = ws.onerror = ws.onclose = null;
    if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
      ws.close();
    }
    ws = null;
  }
  if (currentAudio) {
    currentAudio.pause();
    currentAudio = null;
  }
  if (workletNode) {
    workletNode.disconnect();
    workletNode = null;
  }
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop());
    mediaStream = null;
  }
  if (audioCtx) {
    audioCtx.close().catch(() => {});
    audioCtx = null;
  }
  tabGainNode = null;
  audioQueue.length = 0;
  isPlayingDub = false;
}
