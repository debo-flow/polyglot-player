let ws = null;
let audioCtx = null;
let mediaStream = null;
let workletNode = null;
let tabGainNode = null;
let currentAudio = null;
const audioQueue = [];
let isPlayingDub = false;
let manualStop = false;

function reportStatus(status, detail = "") {
  chrome.runtime.sendMessage({ type: "STATUS_UPDATE", status, detail });
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === "OFFSCREEN_START") {
    startCapture(
      msg.streamId,
      msg.targetLang,
      msg.voice,
      msg.rate,
      msg.dubEnabled
    ).catch((err) => {
      reportStatus("Error", err.message || "Audio capture failed");
      cleanup();
    });
  } else if (msg.type === "OFFSCREEN_STOP") {
    manualStop = true;
    cleanup();
    reportStatus("Idle", "Stopped");
  }
});

async function startCapture(streamId, targetLang, voice, rate, dubEnabled) {
  cleanup();
  manualStop = false;
  reportStatus("Connecting", "Connecting to local server...");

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

  ws = new WebSocket(`ws://localhost:8000/ws?${params.toString()}`);

  ws.onopen = () => {
    reportStatus("Live", "Streaming audio");
  };

  ws.onerror = () => {
    reportStatus("Server Offline", "Cannot reach ws://localhost:8000");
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
      if (data.caption) {
        chrome.runtime.sendMessage({ type: "NEW_CAPTION", text: data.caption });
      }
      if (data.audio_b64) {
        if (audioQueue.length >= 2) audioQueue.shift();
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

  currentAudio = new Audio(audioQueue.shift());
  const onDone = () => {
    isPlayingDub = false;
    currentAudio = null;
    if (audioQueue.length === 0 && tabGainNode && audioCtx) {
      tabGainNode.gain.setTargetAtTime(1.0, audioCtx.currentTime, 0.2);
    }
    playNextDub();
  };

  currentAudio.onended = onDone;
  currentAudio.onerror = onDone;
  currentAudio.play().catch(onDone);
}

function cleanup() {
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
