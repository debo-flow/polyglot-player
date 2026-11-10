export type JobStatus =
  | "queued"
  | "transcribing"
  | "translating"
  | "dubbing"
  | "done"
  | "failed";

export type LanguageCode = "hi" | "bn" | "en";
export type SpeakerGender = "male" | "female";

export type CaptionSelection = "off" | LanguageCode;
export type AudioSelection = "original" | LanguageCode;

export const LANGUAGE_LABELS: Record<LanguageCode, string> = {
  hi: "हिन्दी",
  bn: "বাংলা",
  en: "English",
};

// --- Missing Types Added Here ---
export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  daily_video_limit: number;
  max_video_duration_minutes: number;
}

export interface AuthSession {
  access_token: string;
  user: UserProfile;
}

export interface UserUsage {
  user_id: string;
  email: string;
  videos_used_today: number;
  daily_video_limit: number;
  videos_remaining_today: number;
  max_video_duration_minutes: number;
}
// --------------------------------

export interface VoiceOption {
  voice_id: string;
  language_code: string;
  lang: LanguageCode;
  label: string;
  gender: SpeakerGender;
  tier: "Chirp" | "Studio" | "Neural2";
}

export interface VoicePreviewResponse {
  lang: LanguageCode;
  voice_id: string;
  sample_text: string;
  preview_url: string;
}

export interface UploadOptions {
  preserveBackground: boolean;
  preferredVoices: Partial<Record<LanguageCode, string>>;
}

export interface UrlImportPayload {
  url: string;
  preserveBackground: boolean;
  preferredVoices: Partial<Record<LanguageCode, string>>;
}

export type SharedMediaPayload =
  | {
      kind: "file";
      fileUri: string;
      fileName: string;
      mimeType: string;
    }
  | {
      kind: "url";
      url: string;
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
  user_id?: string;
  title: string;
  status: JobStatus;
  created_at: string;
  duration_seconds: number;
  source_url?: string | null;
  source_language?: LanguageCode | null;
  preserve_background: boolean;
  preferred_voices: Partial<Record<LanguageCode, string>>;
  speaker_voice_map: Partial<Record<LanguageCode, Record<string, string>>>;
  detected_speakers_count: number;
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
