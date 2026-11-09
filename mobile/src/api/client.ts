import {
  LanguageCode,
  StatusResponse,
  UploadOptions,
  UploadResponse,
  UrlImportPayload,
  VideoDetail,
  VoiceOption,
  VoicePreviewResponse,
} from "../types/video";

const BASE_URL = (
  process.env.EXPO_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/$/, "");

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `Server returned status ${res.status}`;
    try {
      const errJson = await res.json();
      if (errJson.detail) detail = errJson.detail;
    } catch {
      // Ignore JSON parse error
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export function uploadVideoWithProgress(
  fileUri: string,
  fileName: string,
  mimeType: string,
  options: UploadOptions,
  onProgress: (percent: number) => void
): Promise<UploadResponse> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${BASE_URL}/videos`);

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        const pct = Math.round((event.loaded / event.total) * 100);
        onProgress(pct);
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText));
        } catch {
          reject(new Error("Invalid response from server."));
        }
      } else {
        let message = `Upload failed (${xhr.status})`;
        try {
          const parsed = JSON.parse(xhr.responseText);
          if (parsed.detail) message = parsed.detail;
        } catch {
          // fallback
        }
        reject(new Error(message));
      }
    };

    xhr.onerror = () => {
      reject(
        new Error(
          "Network error while uploading. Ensure your phone and backend server are on the same network."
        )
      );
    };

    const formData = new FormData();
    formData.append("file", {
      uri: fileUri,
      name: fileName || "upload.mp4",
      type: mimeType || "video/mp4",
    } as unknown as Blob);
    formData.append(
      "preserve_background",
      options.preserveBackground ? "true" : "false"
    );
    formData.append(
      "preferred_voices_json",
      JSON.stringify(options.preferredVoices || {})
    );

    xhr.send(formData);
  });
}

export async function importVideoByUrl(
  payload: UrlImportPayload
): Promise<UploadResponse> {
  const res = await fetch(`${BASE_URL}/videos/import-url`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      url: payload.url,
      preserve_background: payload.preserveBackground,
      preferred_voices: payload.preferredVoices,
    }),
  });
  return handleResponse<UploadResponse>(res);
}

export async function fetchVoicesCatalog(): Promise<
  Record<LanguageCode, VoiceOption[]>
> {
  const res = await fetch(`${BASE_URL}/voices`);
  return handleResponse<Record<LanguageCode, VoiceOption[]>>(res);
}

export async function fetchVoicePreview(
  lang: LanguageCode,
  voiceId: string
): Promise<VoicePreviewResponse> {
  const params = new URLSearchParams({ lang, voice_id: voiceId });
  const res = await fetch(`${BASE_URL}/voices/preview?${params.toString()}`);
  return handleResponse<VoicePreviewResponse>(res);
}

export async function redubVideo(
  videoId: string,
  preserveBackground: boolean,
  preferredVoices: Partial<Record<LanguageCode, string>>
): Promise<StatusResponse> {
  const res = await fetch(`${BASE_URL}/videos/${videoId}/redub`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      preserve_background: preserveBackground,
      preferred_voices: preferredVoices,
    }),
  });
  return handleResponse<StatusResponse>(res);
}

export async function fetchVideoStatus(videoId: string): Promise<StatusResponse> {
  const res = await fetch(`${BASE_URL}/videos/${videoId}/status`);
  return handleResponse<StatusResponse>(res);
}

export async function retryVideoJob(videoId: string): Promise<StatusResponse> {
  const res = await fetch(`${BASE_URL}/videos/${videoId}/retry`, {
    method: "POST",
  });
  return handleResponse<StatusResponse>(res);
}

export async function retranslateVideo(videoId: string): Promise<StatusResponse> {
  const res = await fetch(`${BASE_URL}/videos/${videoId}/retranslate`, {
    method: "POST",
  });
  return handleResponse<StatusResponse>(res);
}

export async function fetchVideoDetail(videoId: string): Promise<VideoDetail> {
  const res = await fetch(`${BASE_URL}/videos/${videoId}`);
  return handleResponse<VideoDetail>(res);
}

export async function fetchVideosList(): Promise<VideoDetail[]> {
  const res = await fetch(`${BASE_URL}/videos`);
  return handleResponse<VideoDetail[]>(res);
}

export async function fetchVttText(url: string): Promise<string> {
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`Caption file returned HTTP ${res.status}`);
  }
  return res.text();
}
