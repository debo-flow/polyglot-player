// extension/content.js
let captionBox = null;

function getCaptionBox() {
  if (!captionBox) {
    captionBox = document.createElement("div");
    captionBox.id = "livedub-caption-overlay";
    document.body.appendChild(captionBox);
  }
  return captionBox;
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === "RENDER_CAPTION") {
    const box = getCaptionBox();
    box.textContent = msg.text;
    box.style.display = "block";
  } else if (msg.type === "CLEAR_CAPTION" && captionBox) {
    captionBox.style.display = "none";
  }
});
