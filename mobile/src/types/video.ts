export type JobStatus =
  | "queued"
  | "transcribing"
  | "translating"
  | "dubbing"
  | "done"
  | "failed";

export type LanguageCode = "hi" | "bn" | "en";

export type CaptionSelection = "off" | LanguageCode;
export type AudioSelection = "original" | LanguageCode;

export const LANGUAGE_LABELS: Record<LanguageCode, string> = {
  hi: "हिन्दी",
  bn: "বাংলা",
  en: "English",
};

export interface UploadResponse {
  video_id: string;
  status: JobStatus;
}

export interface StatusResponse {
  video_id: string;
  status: JobStatus;
  progress_percent: number;
  progress_message: string;
  error_message?: string | null;
  retry_count: number;
  source_language?: LanguageCode | null;
}

export interface VideoDetail {
  video_id: string;
  title: string;
  status: JobStatus;
  created_at: string;
  duration_seconds: number;
  source_language?: LanguageCode | null;
  error_message?: string | null;
  video_url: string;
  captions: Partial<Record<LanguageCode, string>>;
  dubbed_audio: Partial<Record<LanguageCode, string>>;
}

export interface VttCue {
  start: number;
  end: number;
  text: string;
}
