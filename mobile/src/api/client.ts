import { API_BASE_URL } from "../config/env";
import {
  AuthSession,
  LanguageCode,
  StatusResponse,
  UploadOptions,
  UploadResponse,
  UrlImportPayload,
  UserUsage,
  VideoDetail,
  VoiceOption,
  VoicePreviewResponse,
} from "../types/video";

let authToken: string | null = null;

export function setApiAuthToken(token: string | null) {
  authToken = token;
}

function getAuthHeaders(
  extra: Record<string, string> = {}
): Record<string, string> {
  const headers: Record<string, string> = { ...extra };
  if (authToken) {
    headers["Authorization"] = `Bearer ${authToken}`;
  }
  return headers;
}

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

export async function registerWithEmail(
  email: string,
  password: string,
  fullName: string
): Promise<AuthSession> {
  const res = await fetch(`${API_BASE_URL}/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password, full_name: fullName }),
  });
  return handleResponse<AuthSession>(res);
}

export async function loginWithEmail(
  email: string,
  password: string
): Promise<AuthSession> {
  const res = await fetch(`${API_BASE_URL}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  return handleResponse<AuthSession>(res);
}

export async function loginWithGoogleIdToken(
  idToken: string
): Promise<AuthSession> {
  const res = await fetch(`${API_BASE_URL}/auth/google`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id_token: idToken }),
  });
  return handleResponse<AuthSession>(res);
}

export async function fetchMyUsage(): Promise<UserUsage> {
  const res = await fetch(`${API_BASE_URL}/users/me/usage`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<UserUsage>(res);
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
    xhr.open("POST", `${API_BASE_URL}/videos`);
    if (authToken) {
      xhr.setRequestHeader("Authorization", `Bearer ${authToken}`);
    }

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
  const res = await fetch(`${API_BASE_URL}/videos/import-url`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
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
  const res = await fetch(`${API_BASE_URL}/voices`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<Record<LanguageCode, VoiceOption[]>>(res);
}

export async function fetchVoicePreview(
  lang: LanguageCode,
  voiceId: string
): Promise<VoicePreviewResponse> {
  const params = new URLSearchParams({ lang, voice_id: voiceId });
  const res = await fetch(
    `${API_BASE_URL}/voices/preview?${params.toString()}`,
    {
      headers: getAuthHeaders(),
    }
  );
  return handleResponse<VoicePreviewResponse>(res);
}

export async function redubVideo(
  videoId: string,
  preserveBackground: boolean,
  preferredVoices: Partial<Record<LanguageCode, string>>
): Promise<StatusResponse> {
  const res = await fetch(`${API_BASE_URL}/videos/${videoId}/redub`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({
      preserve_background: preserveBackground,
      preferred_voices: preferredVoices,
    }),
  });
  return handleResponse<StatusResponse>(res);
}

export async function fetchVideoStatus(videoId: string): Promise<StatusResponse> {
  const res = await fetch(`${API_BASE_URL}/videos/${videoId}/status`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<StatusResponse>(res);
}

export async function retryVideoJob(videoId: string): Promise<StatusResponse> {
  const res = await fetch(`${API_BASE_URL}/videos/${videoId}/retry`, {
    method: "POST",
    headers: getAuthHeaders(),
  });
  return handleResponse<StatusResponse>(res);
}

export async function retranslateVideo(videoId: string): Promise<StatusResponse> {
  const res = await fetch(`${API_BASE_URL}/videos/${videoId}/retranslate`, {
    method: "POST",
    headers: getAuthHeaders(),
  });
  return handleResponse<StatusResponse>(res);
}

export async function fetchVideoDetail(videoId: string): Promise<VideoDetail> {
  const res = await fetch(`${API_BASE_URL}/videos/${videoId}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<VideoDetail>(res);
}

export async function fetchVideosList(): Promise<VideoDetail[]> {
  const res = await fetch(`${API_BASE_URL}/videos`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<VideoDetail[]>(res);
}

export async function fetchVttText(url: string): Promise<string> {
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`Caption file returned HTTP ${res.status}`);
  }
  return res.text();
}
