from enum import Enum
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class JobStatus(str, Enum):
    QUEUED = "queued"
    TRANSCRIBING = "transcribing"
    TRANSLATING = "translating"
    DUBBING = "dubbing"
    DONE = "done"
    FAILED = "failed"


class WordTimestamp(BaseModel):
    word: str
    start: float
    end: float


class TranscriptSegment(BaseModel):
    id: int
    start: float
    end: float
    text: str
    words: List[WordTimestamp] = Field(default_factory=list)


class VideoMetadata(BaseModel):
    video_id: str
    title: str
    original_filename: str
    created_at: str
    status: JobStatus = JobStatus.QUEUED
    progress_percent: int = 0
    progress_message: str = "Queued for processing"
    error_message: Optional[str] = None
    retry_count: int = 0
    duration_seconds: float = 0.0
    source_language: Optional[str] = None
    video_rel_path: str = ""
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
    source_language: Optional[str] = None
    captions: Dict[str, str] = Field(default_factory=dict)
    dubbed_audio: Dict[str, str] = Field(default_factory=dict)
    error_message: Optional[str] = None
