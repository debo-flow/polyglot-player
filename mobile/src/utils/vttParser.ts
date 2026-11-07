import { VttCue } from "../types/video";

function parseTimestampToSeconds(raw: string): number {
  const cleaned = raw.trim().replace(",", ".");
  const parts = cleaned.split(":");
  if (parts.length === 3) {
    const hours = parseFloat(parts[0]);
    const minutes = parseFloat(parts[1]);
    const seconds = parseFloat(parts[2]);
    return hours * 3600 + minutes * 60 + seconds;
  }
  if (parts.length === 2) {
    const minutes = parseFloat(parts[0]);
    const seconds = parseFloat(parts[1]);
    return minutes * 60 + seconds;
  }
  return 0;
}

/**
 * Parses a WebVTT (.vtt) file string into sorted VttCue objects for real-time playback sync.
 */
export function parseVtt(vttText: string): VttCue[] {
  const normalized = vttText.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const blocks = normalized.split("\n\n");
  const cues: VttCue[] = [];

  for (const block of blocks) {
    const lines = block
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean);

    if (lines.length === 0 || lines[0].startsWith("WEBVTT")) {
      continue;
    }

    const arrowLineIdx = lines.findIndex((l) => l.includes("-->"));
    if (arrowLineIdx === -1) continue;

    const [startRaw, endRaw] = lines[arrowLineIdx].split("-->");
    const start = parseTimestampToSeconds(startRaw);
    const end = parseTimestampToSeconds(endRaw.split(" ")[0]);
    const text = lines.slice(arrowLineIdx + 1).join("\n");

    if (!isNaN(start) && !isNaN(end) && text) {
      cues.push({ start, end, text });
    }
  }

  return cues;
}
