let ws = null;
let audioCtx = null;
let mediaStream = null;
let workletNode = null;
let tabGainNode = null;
let currentAudio = null;
let currentBlobUrl = null;
const audioQueue = [];
let isPlayingDub = false;
let manualStop = false;
let syncModeEnabled = false;
let videoPausedBySync = false;
let captureGeneration = 0;

const MAX_AUDIO_QUEUE = 5;
const MAX_WS_BUFFERED_BYTES = 256 * 1024;

function reportStatus(status, detail = "") {
  chrome.runtime.sendMessage({ type: "STATUS_UPDATE", status, detail }).catch(() => {});
}

function requestVideoSync(action) {
  if (action === "pause" && !videoPausedBySync) {
    videoPausedBySync = true;
    chrome.runtime.sendMessage({ type: "SYNC_VIDEO", action: "pause" }).catch(() => {});
  } else if (action === "resume" && videoPausedBySync) {
    videoPausedBySync = false;
    chrome.runtime.sendMessage({ type: "SYNC_VIDEO", action: "resume" }).catch(() => {});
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

  let parsed;
  try {
    parsed = new URL(base);
  } catch {
    throw new Error(`Invalid backend URL: ${rawUrl}`);
  }

  if (parsed.protocol !== "ws:" && parsed.protocol !== "wss:") {
    throw new Error("Backend URL must use ws://, wss://, http://, or https://");
  }

  if (!parsed.pathname.endsWith("/ws")) {
    parsed.pathname = parsed.pathname.replace(/\/+$/, "") + "/ws";
  }

  params.forEach((value, key) => {
    parsed.searchParams.set(key, value);
  });

  return parsed.toString();
}

function base64ToBlobUrl(b64, mimeType = "audio/mpeg") {
  const binStr = atob(b64);
  const bytes = new Uint8Array(binStr.length);
  for (let i = 0; i < binStr.length; i++) {
    bytes[i] = binStr.charCodeAt(i);
  }
  return URL.createObjectURL(new Blob([bytes], { type: mimeType }));
}

function releaseCurrentAudio() {
  if (currentAudio) {
    currentAudio.onended = null;
    currentAudio.onerror = null;
    currentAudio.pause();
    currentAudio = null;
  }
  if (currentBlobUrl) {
    URL.revokeObjectURL(currentBlobUrl);
    currentBlobUrl = null;
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === "OFFSCREEN_START") {
    sendResponse({ ok: true });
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
    return false;
  }

  if (msg.type === "OFFSCREEN_UPDATE_CONFIG") {
    if (typeof msg.syncMode === "boolean") {
      syncModeEnabled = msg.syncMode;
      if (!syncModeEnabled) requestVideoSync("resume");
    }
    let sent = false;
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
      sent = true;
    }
    sendResponse({ ok: true, sent });
    return false;
  }

  if (msg.type === "OFFSCREEN_STOP") {
    manualStop = true;
    cleanup();
    reportStatus("Idle", "Stopped");
    sendResponse({ ok: true });
    return false;
  }

  return false;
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
  const myGen = captureGeneration;
  manualStop = false;
  syncModeEnabled = Boolean(syncMode);
  reportStatus("Connecting", "Connecting to backend...");

  const params = new URLSearchParams({
    target: targetLang || "bn",
    dub: String(Boolean(dubEnabled)),
    voice: voice || "",
    rate: rate || "+10%",
  });
  const wsUrl = buildWebSocketUrl(serverUrl, params);

  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: "tab",
        chromeMediaSourceId: streamId,
      },
    },
    video: false,
  });

  if (myGen !== captureGeneration || manualStop) {
    stream.getTracks().forEach((t) => t.stop());
    return;
  }
  mediaStream = stream;

  // Keep native sample rate so original video audio retains full fidelity;
  // pcm-processor.js downsamples only the backend stream to 16kHz mono.
  audioCtx = new AudioContext();
  if (audioCtx.state === "suspended") {
    await audioCtx.resume();
  }
  if (myGen !== captureGeneration || manualStop) {
    cleanup();
    return;
  }

  const source = audioCtx.createMediaStreamSource(mediaStream);

  tabGainNode = audioCtx.createGain();
  tabGainNode.gain.value = 1.0;
  source.connect(tabGainNode);
  tabGainNode.connect(audioCtx.destination);

  await audioCtx.audioWorklet.addModule(chrome.runtime.getURL("pcm-processor.js"));
  if (myGen !== captureGeneration || manualStop) {
    cleanup();
    return;
  }

  workletNode = new AudioWorkletNode(audioCtx, "pcm-processor");
  source.connect(workletNode);

  ws = new WebSocket(wsUrl);

  ws.onopen = () => {
    if (myGen !== captureGeneration) return;
    reportStatus("Live", "Streaming audio");
  };

  ws.onerror = () => {
    if (myGen !== captureGeneration) return;
    reportStatus("Server Offline", `Cannot reach ${serverUrl || "ws://localhost:8000"}`);
  };

  ws.onclose = (event) => {
    if (myGen !== captureGeneration) return;
    if (!manualStop) {
      const reason = event.reason ? ` (${event.reason})` : "";
      reportStatus("Server Offline", `Connection closed${reason}`);
    }
    cleanup();
  };

  workletNode.port.onmessage = (event) => {
    if (
      myGen === captureGeneration &&
      ws &&
      ws.readyState === WebSocket.OPEN &&
      ws.bufferedAmount < MAX_WS_BUFFERED_BYTES
    ) {
      ws.send(event.data);
    }
  };

  ws.onmessage = (event) => {
    if (myGen !== captureGeneration) return;
    try {
      const data = JSON.parse(event.data);
      if (data.type === "error") {
        reportStatus("Error", data.message || "Backend reported an error");
        return;
      }
      if (data.type === "config_ack") {
        return;
      }
      if (data.tts_error) {
        reportStatus("Live", `Caption ok; TTS warning: ${data.tts_error}`);
      }
      if (data.caption || data.original) {
        chrome.runtime
          .sendMessage({
            type: "NEW_CAPTION",
            original: data.original || "",
            caption: data.caption || "",
          })
          .catch(() => {});
      }
      if (data.audio_b64) {
        if (audioQueue.length >= MAX_AUDIO_QUEUE) {
          audioQueue.shift();
        }
        audioQueue.push(data.audio_b64);
        playNextDub(myGen);
      }
    } catch (err) {
      console.error("Failed to parse server message:", err);
    }
  };
}

function playNextDub(gen) {
  if (gen !== captureGeneration || isPlayingDub || audioQueue.length === 0) return;
  isPlayingDub = true;

  if (tabGainNode && audioCtx) {
    tabGainNode.gain.setTargetAtTime(0.15, audioCtx.currentTime, 0.1);
  }

  const nextB64 = audioQueue.shift();
  try {
    currentBlobUrl = base64ToBlobUrl(nextB64, "audio/mpeg");
  } catch (err) {
    console.error("Invalid dubbed audio payload:", err);
    isPlayingDub = false;
    playNextDub(gen);
    return;
  }

  currentAudio = new Audio(currentBlobUrl);
  currentAudio.preservesPitch = true;

  if (syncModeEnabled && audioQueue.length >= 1) {
    requestVideoSync("pause");
  }

  if (audioQueue.length >= 3) {
    currentAudio.playbackRate = 1.3;
  } else if (audioQueue.length >= 1) {
    currentAudio.playbackRate = 1.15;
  } else {
    currentAudio.playbackRate = 1.0;
  }

  const onDone = () => {
    if (gen !== captureGeneration) return;
    releaseCurrentAudio();
    isPlayingDub = false;
    if (audioQueue.length === 0) {
      requestVideoSync("resume");
      if (tabGainNode && audioCtx) {
        tabGainNode.gain.setTargetAtTime(1.0, audioCtx.currentTime, 0.2);
      }
    }
    playNextDub(gen);
  };

  currentAudio.onended = onDone;
  currentAudio.onerror = onDone;
  currentAudio.play().catch(onDone);
}

function cleanup() {
  captureGeneration += 1;
  requestVideoSync("resume");

  if (ws) {
    ws.onopen = ws.onmessage = ws.onerror = ws.onclose = null;
    if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
      ws.close();
    }
    ws = null;
  }
  releaseCurrentAudio();
  if (workletNode) {
    workletNode.port.onmessage = null;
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
