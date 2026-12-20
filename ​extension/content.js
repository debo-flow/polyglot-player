(() => {
  if (window.__polyglotPlayerInjected) return;
  window.__polyglotPlayerInjected = true;

  const MAX_TRANSCRIPT_ENTRIES = 5000;

  let captionBox = null;
  let originalEl = null;
  let translatedEl = null;
  let toastEl = null;
  let hideTimer = null;
  let toastTimer = null;

  let syncedVideo = null;
  let pausedByExtension = false;
  let manualPlayListener = null;

  const transcript = [];
  let sessionStartMs = null;

  const overlaySettings = {
    dualCaptions: true,
    fontSize: 20,
    bgOpacity: 0.78,
    posLeftPct: null,
    posTopPct: null,
  };

  function hasValidContext() {
    return typeof chrome !== "undefined" && Boolean(chrome.runtime?.id);
  }

  function clampPct(value, max = 90) {
    return Math.min(max, Math.max(0, Number(value)));
  }

  if (hasValidContext()) {
    chrome.storage.local.get(
      ["dualCaptions", "fontSize", "bgOpacity", "posLeftPct", "posTopPct"],
      (res) => {
        if (chrome.runtime.lastError) return;
        if (typeof res.dualCaptions === "boolean") {
          overlaySettings.dualCaptions = res.dualCaptions;
        }
        if (typeof res.fontSize === "number") overlaySettings.fontSize = res.fontSize;
        if (typeof res.bgOpacity === "number") overlaySettings.bgOpacity = res.bgOpacity;
        if (typeof res.posLeftPct === "number") {
          overlaySettings.posLeftPct = clampPct(res.posLeftPct);
        }
        if (typeof res.posTopPct === "number") {
          overlaySettings.posTopPct = clampPct(res.posTopPct);
        }
        applyOverlayStyles();
      }
    );
  }

  function getActiveVideo() {
    const videos = Array.from(document.querySelectorAll("video"));
    return videos.find((v) => !v.paused && v.readyState >= 2) || videos[0] || null;
  }

  function getActiveVideoTimeSec() {
    const video = getActiveVideo();
    if (video && Number.isFinite(video.currentTime)) {
      return video.currentTime;
    }
    if (sessionStartMs === null) sessionStartMs = Date.now();
    return (Date.now() - sessionStartMs) / 1000;
  }

  function getOverlayContainer() {
    return (
      document.fullscreenElement ||
      document.webkitFullscreenElement ||
      document.body
    );
  }

  function showToast(message) {
    if (!toastEl) {
      toastEl = document.createElement("div");
      toastEl.id = "livedub-toast";
      Object.assign(toastEl.style, {
        position: "fixed",
        top: "20px",
        right: "20px",
        padding: "8px 14px",
        background: "rgba(20, 20, 20, 0.88)",
        color: "#fff",
        fontFamily: "system-ui, -apple-system, sans-serif",
        fontSize: "13px",
        fontWeight: "600",
        borderRadius: "8px",
        zIndex: "2147483647",
        pointerEvents: "none",
        boxShadow: "0 4px 12px rgba(0,0,0,0.35)",
        transition: "opacity 0.2s ease",
      });
    }

    const container = getOverlayContainer();
    if (container && toastEl.parentNode !== container) {
      container.appendChild(toastEl);
    }

    toastEl.textContent = message;
    toastEl.style.opacity = "1";
    toastEl.style.display = "block";

    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      if (toastEl) {
        toastEl.style.opacity = "0";
        setTimeout(() => {
          if (toastEl) toastEl.style.display = "none";
        }, 220);
      }
    }, 2200);
  }

  function detachPlayListener() {
    if (syncedVideo && manualPlayListener) {
      syncedVideo.removeEventListener("play", manualPlayListener);
    }
    manualPlayListener = null;
  }

  function handleVideoSync(action) {
    if (action === "pause") {
      const video = getActiveVideo();
      if (video && !video.paused) {
        detachPlayListener();
        syncedVideo = video;
        pausedByExtension = true;
        manualPlayListener = () => {
          pausedByExtension = false;
          detachPlayListener();
          syncedVideo = null;
        };
        video.addEventListener("play", manualPlayListener, { once: true });
        video.pause();
        showToast("Syncing dub audio...");
      }
    } else if (action === "resume") {
      if (pausedByExtension && syncedVideo) {
        const videoToResume = syncedVideo;
        pausedByExtension = false;
        detachPlayListener();
        syncedVideo = null;
        videoToResume.play().catch(() => {});
      }
    }
  }

  function formatSrtTime(totalSeconds) {
    const safe = Math.max(0, Number.isFinite(totalSeconds) ? totalSeconds : 0);
    const hours = Math.floor(safe / 3600);
    const mins = Math.floor((safe % 3600) / 60);
    const secs = Math.floor(safe % 60);
    const ms = Math.round((safe - Math.floor(safe)) * 1000);
    const pad = (n, w = 2) => String(n).padStart(w, "0");
    return `${pad(hours)}:${pad(mins)}:${pad(secs)},${pad(ms, 3)}`;
  }

  function buildSrtContent() {
    return transcript
      .map((entry, idx) => {
        const start = formatSrtTime(entry.startSec);
        const end = formatSrtTime(entry.endSec);
        const lines =
          overlaySettings.dualCaptions &&
          entry.original &&
          entry.original !== entry.caption
            ? `${entry.original}\n${entry.caption}`
            : entry.caption || entry.original;

        return `${idx + 1}\n${start} --> ${end}\n${lines}\n`;
      })
      .join("\n");
  }

  function downloadSrtFile() {
    if (transcript.length === 0) {
      return { ok: false, error: "No captions recorded yet." };
    }
    const srt = buildSrtContent();
    const blob = new Blob(["\uFEFF" + srt], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);

    const safeTitle = (document.title || "livedub-captions")
      .replace(/[\\/:*?"<>|]/g, "")
      .trim()
      .slice(0, 50);

    const a = document.createElement("a");
    a.href = url;
    a.download = `${safeTitle || "livedub-captions"}.srt`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);

    return { ok: true, count: transcript.length };
  }

  function applyOverlayStyles() {
    if (!captionBox) return;

    captionBox.style.setProperty("--livedub-font-size", `${overlaySettings.fontSize}px`);
    captionBox.style.setProperty(
      "--livedub-bg-opacity",
      String(overlaySettings.bgOpacity)
    );

    if (overlaySettings.posLeftPct !== null && overlaySettings.posTopPct !== null) {
      captionBox.style.left = `${clampPct(overlaySettings.posLeftPct)}%`;
      captionBox.style.top = `${clampPct(overlaySettings.posTopPct)}%`;
      captionBox.style.bottom = "auto";
      captionBox.style.transform = "none";
    } else {
      captionBox.style.left = "50%";
      captionBox.style.top = "auto";
      captionBox.style.bottom = "10%";
      captionBox.style.transform = "translateX(-50%)";
    }

    if (originalEl) {
      const showOrig =
        overlaySettings.dualCaptions &&
        originalEl.textContent &&
        originalEl.textContent !== translatedEl?.textContent;
      originalEl.style.display = showOrig ? "block" : "none";
    }
  }

  function attachDragHandlers(el) {
    let dragging = false;
    let offsetX = 0;
    let offsetY = 0;

    el.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      dragging = true;
      el.classList.add("livedub-dragging");

      const rect = el.getBoundingClientRect();
      offsetX = e.clientX - rect.left;
      offsetY = e.clientY - rect.top;

      el.style.left = `${rect.left}px`;
      el.style.top = `${rect.top}px`;
      el.style.bottom = "auto";
      el.style.transform = "none";
      e.preventDefault();
    });

    window.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      const maxLeft = Math.max(0, window.innerWidth - el.offsetWidth);
      const maxTop = Math.max(0, window.innerHeight - el.offsetHeight);
      const left = Math.min(maxLeft, Math.max(0, e.clientX - offsetX));
      const top = Math.min(maxTop, Math.max(0, e.clientY - offsetY));
      el.style.left = `${left}px`;
      el.style.top = `${top}px`;
    });

    window.addEventListener("pointerup", () => {
      if (!dragging) return;
      dragging = false;
      el.classList.remove("livedub-dragging");

      const rect = el.getBoundingClientRect();
      const vw = Math.max(1, window.innerWidth);
      const vh = Math.max(1, window.innerHeight);
      overlaySettings.posLeftPct = clampPct(((rect.left / vw) * 100).toFixed(2));
      overlaySettings.posTopPct = clampPct(((rect.top / vh) * 100).toFixed(2));
      applyOverlayStyles();

      if (hasValidContext()) {
        chrome.storage.local.set({
          posLeftPct: overlaySettings.posLeftPct,
          posTopPct: overlaySettings.posTopPct,
        });
      }
    });
  }

  function mountCaptionBox() {
    if (!captionBox) {
      captionBox = document.createElement("div");
      captionBox.id = "livedub-caption-overlay";
      captionBox.title = "Drag to reposition captions";

      originalEl = document.createElement("div");
      originalEl.className = "livedub-original";

      translatedEl = document.createElement("div");
      translatedEl.className = "livedub-translated";

      captionBox.appendChild(originalEl);
      captionBox.appendChild(translatedEl);
      attachDragHandlers(captionBox);
      applyOverlayStyles();
    }

    const container = getOverlayContainer();
    if (container && captionBox.parentNode !== container) {
      container.appendChild(captionBox);
    }
    return captionBox;
  }

  function onFullscreenChange() {
    if (captionBox) mountCaptionBox();
    if (toastEl) {
      const container = getOverlayContainer();
      if (container && toastEl.parentNode !== container) {
        container.appendChild(toastEl);
      }
    }
  }

  document.addEventListener("fullscreenchange", onFullscreenChange);
  document.addEventListener("webkitfullscreenchange", onFullscreenChange);

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.type === "RENDER_CAPTION") {
      const box = mountCaptionBox();
      const orig = (msg.original || "").trim();
      const trans = (msg.caption || "").trim();

      originalEl.textContent = orig;
      translatedEl.textContent = trans || orig;
      applyOverlayStyles();
      box.style.display = "block";

      const nowSec = getActiveVideoTimeSec();
      if (transcript.length > 0) {
        const prev = transcript[transcript.length - 1];
        if (nowSec > prev.startSec && nowSec < prev.endSec) {
          prev.endSec = nowSec;
        }
      }
      if (transcript.length >= MAX_TRANSCRIPT_ENTRIES) {
        transcript.shift();
      }
      transcript.push({
        startSec: nowSec,
        endSec: nowSec + 4.0,
        original: orig,
        caption: trans || orig,
      });

      clearTimeout(hideTimer);
      hideTimer = setTimeout(() => {
        if (captionBox) captionBox.style.display = "none";
      }, 8000);
      return false;
    }

    if (msg.type === "CLEAR_CAPTION" && captionBox) {
      clearTimeout(hideTimer);
      captionBox.style.display = "none";
      return false;
    }

    if (msg.type === "SYNC_VIDEO") {
      handleVideoSync(msg.action);
      return false;
    }

    if (msg.type === "SHOW_TOAST" && msg.text) {
      showToast(msg.text);
      return false;
    }

    if (msg.type === "UPDATE_OVERLAY_SETTINGS") {
      if (typeof msg.dualCaptions === "boolean") {
        overlaySettings.dualCaptions = msg.dualCaptions;
      }
      if (typeof msg.fontSize === "number") overlaySettings.fontSize = msg.fontSize;
      if (typeof msg.bgOpacity === "number") overlaySettings.bgOpacity = msg.bgOpacity;
      applyOverlayStyles();
      sendResponse({ ok: true });
      return false;
    }

    if (msg.type === "RESET_OVERLAY_POS") {
      overlaySettings.posLeftPct = null;
      overlaySettings.posTopPct = null;
      if (hasValidContext()) {
        chrome.storage.local.remove(["posLeftPct", "posTopPct"]);
      }
      applyOverlayStyles();
      sendResponse({ ok: true });
      return false;
    }

    if (msg.type === "EXPORT_SRT") {
      sendResponse(downloadSrtFile());
      return false;
    }

    return false;
  });
})();
