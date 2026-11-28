let ws = null;
let audioCtx = null;
let mediaStream = null;
let tabGainNode = null;
const audioQueue = [];
let isPlayingDub = false;

chrome.runtime.onMessage.addListener(async (msg) => {
  if (msg.type === "OFFSCREEN_START") {
    await startCapture(msg.streamId, msg.targetLang, msg.dubEnabled);
  } else if (msg.type === "OFFSCREEN_STOP") {
    stopCapture();
  }
});

async function startCapture(streamId, targetLang, dubEnabled) {
  stopCapture();

  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: "tab",
        chromeMediaSourceId: streamId
      }
    },
    video: false
  });

  // 16kHz AudioContext automatically resamples tab audio for faster-whisper
  audioCtx = new AudioContext({ sampleRate: 16000 });
  const source = audioCtx.createMediaStreamSource(mediaStream);

  // Route original audio to speakers with a GainNode for volume ducking
  tabGainNode = audioCtx.createGain();
  tabGainNode.gain.value = 1.0;
  source.connect(tabGainNode);
  tabGainNode.connect(audioCtx.destination);

  ws = new WebSocket(`ws://localhost:8000/ws?target=${targetLang}&dub=${dubEnabled}`);

  await audioCtx.audioWorklet.addModule("pcm-processor.js");
  const workletNode = new AudioWorkletNode(audioCtx, "pcm-processor");
  source.connect(workletNode);

  workletNode.port.onmessage = (event) => {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(event.data);
    }
  };

  ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    if (data.caption) {
      chrome.runtime.sendMessage({ type: "NEW_CAPTION", text: data.caption });
    }
    if (data.audio_b64) {
      audioQueue.push(`data:audio/mp3;base64,${data.audio_b64}`);
      playNextDub();
    }
  };
}

function playNextDub() {
  if (isPlayingDub || audioQueue.length === 0) return;
  isPlayingDub = true;

  // Duck original video volume to 15% while dubbed voice speaks
  if (tabGainNode) tabGainNode.gain.setTargetAtTime(0.15, audioCtx.currentTime, 0.1);

  const audio = new Audio(audioQueue.shift());
  audio.onended = () => {
    isPlayingDub = false;
    if (audioQueue.length === 0 && tabGainNode) {
      tabGainNode.gain.setTargetAtTime(1.0, audioCtx.currentTime, 0.2);
    }
    playNextDub();
  };
  audio.play().catch(() => {
    isPlayingDub = false;
    playNextDub();
  });
}

function stopCapture() {
  if (ws) ws.close();
  if (mediaStream) mediaStream.getTracks().forEach((t) => t.stop());
  if (audioCtx) audioCtx.close();
  audioQueue.length = 0;
  isPlayingDub = false;
}
