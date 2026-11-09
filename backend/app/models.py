from enum import Enum
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class JobStatus(str, Enum):
    QUEUED = "queued"
    TRANSCRIBING = "transcribing"
    TRANSLATING = "translating"
    DUBBING = "dubbing"
    DONE = "done"
    FAILED = "failed"


SpeakerGender = Literal["male", "female"]


class WordTimestamp(BaseModel):
    word: str
    start: float
    end: float


class TranscriptSegment(BaseModel):
    id: int
    start: float
    end: float
    text: str
    speaker_id: str = "SPEAKER_00"
    speaker_gender: SpeakerGender = "female"
    words: List[WordTimestamp] = Field(default_factory=list)


class VoiceOption(BaseModel):
    voice_id: str
    language_code: str
    lang: str
    label: str
    gender: SpeakerGender
    tier: Literal["Chirp", "Studio", "Neural2"]


class VoicePreviewResponse(BaseModel):
    lang: str
    voice_id: str
    sample_text: str
    preview_url: str


class RedubRequest(BaseModel):
    preserve_background: bool = False
    preferred_voices: Dict[str, str] = Field(default_factory=dict)


class UrlImportRequest(BaseModel):
    url: str = Field(..., description="Direct HTTP/HTTPS link to a video file (.mp4, .mov, .webm, .mkv)")
    preserve_background: bool = False
    preferred_voices: Dict[str, str] = Field(default_factory=dict)


class VideoMetadata(BaseModel):
    video_id: str
    title: str
    original_filename: str
    source_url: Optional[str] = None
    created_at: str
    status: JobStatus = JobStatus.QUEUED
    progress_percent: int = 0
    progress_message: str = "Queued for processing"
    error_message: Optional[str] = None
    retry_count: int = 0
    duration_seconds: float = 0.0
    source_language: Optional[str] = None
    preserve_background: bool = False
    preferred_voices: Dict[str, str] = Field(default_factory=dict)
    speaker_voice_map: Dict[str, Dict[str, str]] = Field(default_factory=dict)
    detected_speakers_count: int = 1
    video_rel_path: str = ""
    background_stem_rel_path: Optional[str] = None
    vocals_stem_rel_path: Optional[str] = None
    caption_rel_paths: Dict[str, str] = Field(default_factory=dict)
    dub_audio_rel_paths: Dict[str, str] = Field(default_factory=dict)
    segments_by_lang: Dict[str, List[TranscriptSegment]] = Field(default_factory=dict)


class UploadResponse(BaseModel):
    video_id: str
    status: JobStatus


class StatusResponse(BaseModel):
    video_id: str
    status: JobStatus
    progress_percent: int = 0
    progress_message: str
    error_message: Optional[str] = None
    retry_count: int
    source_language: Optional[str] = None


class VideoDetailResponse(BaseModel):
    video_id: str
    title: str
    status: JobStatus
    created_at: str
    duration_seconds: float
    video_url: str
    source_url: Optional[str] = None
    source_language: Optional[str] = None
    preserve_background: bool = False
    preferred_voices: Dict[str, str] = Field(default_factory=dict)
    speaker_voice_map: Dict[str, Dict[str, str]] = Field(default_factory=dict)
    detected_speakers_count: int = 1
    captions: Dict[str, str]
    dubbed_audio: Dict[str, str] = Field(default_factory=dict)
    error_message: Optional[str] = None
