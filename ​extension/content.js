let captionBox = null;
let hideTimer = null;

function mountCaptionBox() {
  if (!captionBox) {
    captionBox = document.createElement("div");
    captionBox.id = "livedub-caption-overlay";
  }
  const container =
    document.fullscreenElement ||
    document.webkitFullscreenElement ||
    document.body;

  if (container && captionBox.parentNode !== container) {
    container.appendChild(captionBox);
  }
  return captionBox;
}

function onFullscreenChange() {
  if (captionBox) {
    mountCaptionBox();
  }
}

document.addEventListener("fullscreenchange", onFullscreenChange);
document.addEventListener("webkitfullscreenchange", onFullscreenChange);

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === "RENDER_CAPTION") {
    const box = mountCaptionBox();
    box.textContent = msg.text;
    box.style.display = "block";

    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => {
      if (captionBox) captionBox.style.display = "none";
    }, 8000);
  } else if (msg.type === "CLEAR_CAPTION" && captionBox) {
    clearTimeout(hideTimer);
    captionBox.style.display = "none";
  }
});
