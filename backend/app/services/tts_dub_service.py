import hashlib
import logging
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from google.cloud import texttospeech

from app.config import SUPPORTED_LANGUAGES, settings
from app.db import SessionLocal
from app.db_models import TtsCacheEntry
from app.models import SpeakerGender, TranscriptSegment, VoiceOption
from app.services.ffmpeg_service import (
    assemble_dubbed_track_mp3,
    mix_dub_with_ducked_background,
    probe_audio_duration,
    time_stretch_audio_segment,
)

logger = logging.getLogger(__name__)

VOICE_CATALOG: List[VoiceOption] = [
    VoiceOption(
        voice_id="hi-IN-Chirp3-HD-Kore",
        language_code="hi-IN",
        lang="hi",
        label="Kore (Hindi • Female • Chirp HD)",
        gender="female",
        tier="Chirp",
    ),
    VoiceOption(
        voice_id="hi-IN-Neural2-A",
        language_code="hi-IN",
        lang="hi",
        label="Aditi (Hindi • Female • Neural2)",
        gender="female",
        tier="Neural2",
    ),
    VoiceOption(
        voice_id="hi-IN-Neural2-D",
        language_code="hi-IN",
        lang="hi",
        label="Kavya (Hindi • Female • Neural2)",
        gender="female",
        tier="Neural2",
    ),
    VoiceOption(
        voice_id="hi-IN-Chirp3-HD-Fenrir",
        language_code="hi-IN",
        lang="hi",
        label="Fenrir (Hindi • Male • Chirp HD)",
        gender="male",
        tier="Chirp",
    ),
    VoiceOption(
        voice_id="hi-IN-Neural2-B",
        language_code="hi-IN",
        lang="hi",
        label="Rohan (Hindi • Male • Neural2)",
        gender="male",
        tier="Neural2",
    ),
    VoiceOption(
        voice_id="hi-IN-Neural2-C",
        language_code="hi-IN",
        lang="hi",
        label="Vikram (Hindi • Male • Neural2)",
        gender="male",
        tier="Neural2",
    ),
    VoiceOption(
        voice_id="bn-IN-Chirp3-HD-Kore",
        language_code="bn-IN",
        lang="bn",
        label="Kore (Bengali • Female • Chirp HD)",
        gender="female",
        tier="Chirp",
    ),
    VoiceOption(
        voice_id="bn-IN-Neural2-A",
        language_code="bn-IN",
        lang="bn",
        label="Ananya (Bengali • Female • Neural2)",
        gender="female",
        tier="Neural2",
    ),
    VoiceOption(
        voice_id="bn-IN-Chirp3-HD-Fenrir",
        language_code="bn-IN",
        lang="bn",
        label="Fenrir (Bengali • Male • Chirp HD)",
        gender="male",
        tier="Chirp",
    ),
    VoiceOption(
        voice_id="bn-IN-Neural2-B",
        language_code="bn-IN",
        lang="bn",
        label="Arjun (Bengali • Male • Neural2)",
        gender="male",
        tier="Neural2",
    ),
    VoiceOption(
        voice_id="en-US-Journey-F",
        language_code="en-US",
        lang="en",
        label="Journey F (English • Female • Chirp)",
        gender="female",
        tier="Chirp",
    ),
    VoiceOption(
        voice_id="en-US-Studio-O",
        language_code="en-US",
        lang="en",
        label="Studio O (English • Female • Studio)",
        gender="female",
        tier="Studio",
    ),
    VoiceOption(
        voice_id="en-US-Neural2-F",
        language_code="en-US",
        lang="en",
        label="Emma (English • Female • Neural2)",
        gender="female",
        tier="Neural2",
    ),
    VoiceOption(
        voice_id="en-US-Journey-D",
        language_code="en-US",
        lang="en",
        label="Journey D (English • Male • Chirp)",
        gender="male",
        tier="Chirp",
    ),
    VoiceOption(
        voice_id="en-US-Studio-Q",
        language_code="en-US",
        lang="en",
        label="Studio Q (English • Male • Studio)",
        gender="male",
        tier="Studio",
    ),
    VoiceOption(
        voice_id="en-US-Neural2-D",
        language_code="en-US",
        lang="en",
        label="Liam (English • Male • Neural2)",
        gender="male",
        tier="Neural2",
    ),
]

PREVIEW_SAMPLE_TEXTS: Dict[str, str] = {
    "hi": "नमस्ते! पॉलीग्लॉट प्लेयर में आपकी चुनी हुई आवाज़ ऐसी सुनाई देगी।",
    "bn": "নমস্কার! পলিগ্লট প্লেয়ারে আপনার নির্বাচিত কণ্ঠস্বর এমন শোনাবে।",
    "en": "Hello! This is a preview of your selected voice in Polyglot Player.",
}

FALLBACK_NEURAL2_BY_LANG_GENDER: Dict[Tuple[str, SpeakerGender], Tuple[str, str]] = {
    ("hi", "female"): ("hi-IN", "hi-IN-Neural2-A"),
    ("hi", "male"): ("hi-IN", "hi-IN-Neural2-B"),
    ("bn", "female"): ("bn-IN", "bn-IN-Neural2-A"),
    ("bn", "male"): ("bn-IN", "bn-IN-Neural2-B"),
    ("en", "female"): ("en-US", "en-US-Neural2-F"),
    ("en", "male"): ("en-US", "en-US-Neural2-D"),
}

MAX_TTS_ATTEMPTS = 3


class DubbingError(RuntimeError):
    """Raised when TTS synthesis or audio assembly fails."""


def _get_tts_client() -> texttospeech.TextToSpeechClient:
    return texttospeech.TextToSpeechClient()


def list_voices_by_language() -> Dict[str, List[VoiceOption]]:
    grouped: Dict[str, List[VoiceOption]] = {"hi": [], "bn": [], "en": []}
    for v in VOICE_CATALOG:
        grouped.setdefault(v.lang, []).append(v)
    return grouped


def get_voice_option(voice_id: str) -> Optional[VoiceOption]:
    for v in VOICE_CATALOG:
        if v.voice_id == voice_id:
            return v
    return None


def compute_tts_cache_key(text: str, voice_id: str, lang: str) -> str:
    """
    Computes a deterministic SHA-256 hash of `(normalized_text, voice_id, language)`
    so identical phrases across any video reuse the cached TTS synthesis.
    """
    normalized_text = " ".join(text.strip().split())
    payload = f"{lang.strip().lower()}|{voice_id.strip()}|{normalized_text}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _record_tts_cache_db(
    cache_key: str,
    lang: str,
    voice_id: str,
    char_count: int,
    rel_path: str,
    is_hit: bool,
) -> None:
    db = SessionLocal()
    try:
        entry = (
            db.query(TtsCacheEntry)
            .filter(TtsCacheEntry.cache_key == cache_key)
            .first()
        )
        now = datetime.now(timezone.utc)
        if not entry:
            entry = TtsCacheEntry(
                cache_key=cache_key,
                language_code=lang,
                voice_id=voice_id,
                char_count=char_count,
                rel_path=rel_path,
                hit_count=1 if is_hit else 0,
                created_at=now,
                last_used_at=now,
            )
            db.add(entry)
        else:
            if is_hit:
                entry.hit_count = (entry.hit_count or 0) + 1
            entry.last_used_at = now
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


def assign_voices_to_speakers(
    segments: List[TranscriptSegment],
    lang: str,
    preferred_voice_id: Optional[str] = None,
) -> Dict[str, str]:
    lang_voices = [v for v in VOICE_CATALOG if v.lang == lang]
    female_pool = [v.voice_id for v in lang_voices if v.gender == "female"]
    male_pool = [v.voice_id for v in lang_voices if v.gender == "male"]

    preferred_opt = get_voice_option(preferred_voice_id) if preferred_voice_id else None
    if preferred_opt and preferred_opt.lang == lang:
        if preferred_opt.gender == "female":
            female_pool = [preferred_opt.voice_id] + [
                v for v in female_pool if v != preferred_opt.voice_id
            ]
        else:
            male_pool = [preferred_opt.voice_id] + [
                v for v in male_pool if v != preferred_opt.voice_id
            ]

    speaker_to_voice: Dict[str, str] = {}
    female_idx = 0
    male_idx = 0

    for idx, seg in enumerate(segments):
        spk = seg.speaker_id or "SPEAKER_00"
        if spk in speaker_to_voice:
            continue

        if (
            idx == 0
            and preferred_opt
            and preferred_opt.lang == lang
            and preferred_opt.voice_id not in speaker_to_voice.values()
        ):
            speaker_to_voice[spk] = preferred_opt.voice_id
            if preferred_opt.gender == "female":
                female_idx += 1
            else:
                male_idx += 1
            continue

        if seg.speaker_gender == "male" and male_pool:
            chosen = male_pool[male_idx % len(male_pool)]
            male_idx += 1
        elif female_pool:
            chosen = female_pool[female_idx % len(female_pool)]
            female_idx += 1
        else:
            chosen = FALLBACK_NEURAL2_BY_LANG_GENDER[(lang, seg.speaker_gender)][1]

        speaker_to_voice[spk] = chosen

    return speaker_to_voice


def synthesize_segment_speech(
    client: texttospeech.TextToSpeechClient,
    text: str,
    lang: str,
    output_mp3_path: Path,
    voice_id: Optional[str] = None,
    speaker_gender: SpeakerGender = "female",
    max_attempts: int = MAX_TTS_ATTEMPTS,
    cache_dir: Optional[Path] = None,
) -> Tuple[Path, bool, int]:
    """
    Synthesizes a segment using Google Cloud TTS with a global SHA-256 phrase cache
    keyed by `(text, voice_id, lang)`.
    Returns `(output_mp3_path, was_cache_hit, char_count)`.
    """
    clean_text = " ".join(text.strip().split())
    char_count = len(clean_text)

    voice_opt = get_voice_option(voice_id) if voice_id else None
    if voice_opt:
        language_code = voice_opt.language_code
        primary_name = voice_opt.voice_id
        gender = voice_opt.gender
    else:
        language_code, primary_name = FALLBACK_NEURAL2_BY_LANG_GENDER.get(
            (lang, speaker_gender), ("en-US", "en-US-Neural2-F")
        )
        gender = speaker_gender

    # 1. Check global TTS cache by SHA-256 of (text, voice_id, language)
    effective_cache_dir = cache_dir or (settings.data_dir / "_tts_cache")
    effective_cache_dir.mkdir(parents=True, exist_ok=True)
    cache_key = compute_tts_cache_key(clean_text, primary_name, lang)
    cached_mp3_path = effective_cache_dir / f"{cache_key}.mp3"
    rel_cache_path = f"_tts_cache/{cached_mp3_path.name}"

    if cached_mp3_path.exists() and cached_mp3_path.stat().st_size > 0:
        shutil.copyfile(str(cached_mp3_path), str(output_mp3_path))
        _record_tts_cache_db(
            cache_key, lang, primary_name, char_count, rel_cache_path, is_hit=True
        )
        return output_mp3_path, True, char_count

    fallback_lang_code, fallback_name = FALLBACK_NEURAL2_BY_LANG_GENDER.get(
        (lang, gender), ("en-US", "en-US-Neural2-F")
    )

    synthesis_input = texttospeech.SynthesisInput(text=clean_text)
    audio_config = texttospeech.AudioConfig(
        audio_encoding=texttospeech.AudioEncoding.MP3,
        speaking_rate=1.0,
    )

    last_exc: Optional[Exception] = None
    for attempt in range(1, max_attempts + 1):
        chosen_lang_code = language_code if attempt == 1 else fallback_lang_code
        chosen_voice_name = primary_name if attempt == 1 else fallback_name

        try:
            voice_params = texttospeech.VoiceSelectionParams(
                language_code=chosen_lang_code,
                name=chosen_voice_name,
            )
            response = client.synthesize_speech(
                input=synthesis_input,
                voice=voice_params,
                audio_config=audio_config,
            )
            cached_mp3_path.write_bytes(response.audio_content)
            shutil.copyfile(str(cached_mp3_path), str(output_mp3_path))
            _record_tts_cache_db(
                cache_key,
                lang,
                primary_name,
                char_count,
                rel_cache_path,
                is_hit=False,
            )
            return output_mp3_path, False, char_count
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "TTS synthesis (%s) failed on attempt %d/%d: %s",
                chosen_voice_name,
                attempt,
                max_attempts,
                exc,
            )
            if attempt < max_attempts:
                time.sleep(0.8 * attempt)

    raise DubbingError(
        f"Google TTS failed for language '{lang}' (voice {primary_name}) after {max_attempts} attempts: {last_exc}"
    )


def synthesize_or_get_voice_preview(
    previews_dir: Path,
    lang: str,
    voice_id: str,
    tts_client: Optional[texttospeech.TextToSpeechClient] = None,
) -> Tuple[Path, str]:
    previews_dir.mkdir(parents=True, exist_ok=True)
    sample_text = PREVIEW_SAMPLE_TEXTS.get(lang, PREVIEW_SAMPLE_TEXTS["en"])
    digest = compute_tts_cache_key(sample_text, voice_id, lang)[:12]
    preview_path = previews_dir / f"preview_{lang}_{voice_id}_{digest}.mp3"

    if preview_path.exists() and preview_path.stat().st_size > 0:
        return preview_path, sample_text

    client = tts_client or _get_tts_client()
    synthesize_segment_speech(
        client=client,
        text=sample_text,
        lang=lang,
        output_mp3_path=preview_path,
        voice_id=voice_id,
    )
    return preview_path, sample_text


def generate_dubbed_tracks_for_video(
    video_dir: Path,
    total_duration_seconds: float,
    segments_by_lang: Dict[str, List[TranscriptSegment]],
    preferred_voices: Optional[Dict[str, str]] = None,
    preserve_background: bool = False,
    background_stem_path: Optional[Path] = None,
    on_progress: Optional[Callable[[int, str], None]] = None,
    tts_client: Optional[texttospeech.TextToSpeechClient] = None,
) -> Tuple[Dict[str, Path], Dict[str, Dict[str, str]], int, int]:
    """
    Generates synchronized multi-speaker dubbed MP3 tracks per language and returns:
    `(output_mp3_paths, speaker_voice_map_by_lang, tts_chars_billed, tts_chars_cached)`.
    """
    client = tts_client or _get_tts_client()
    scratch_dir = video_dir / "tts_scratch"
    scratch_dir.mkdir(parents=True, exist_ok=True)
    preferred_voices = preferred_voices or {}

    languages = [lang for lang in SUPPORTED_LANGUAGES.keys() if lang in segments_by_lang]
    total_segments_all_langs = max(
        1, sum(len(segments_by_lang.get(l, [])) for l in languages)
    )
    processed_segments = 0
    output_mp3_paths: Dict[str, Path] = {}
    speaker_voice_map_by_lang: Dict[str, Dict[str, str]] = {}
    tts_chars_billed = 0
    tts_chars_cached = 0

    try:
        for lang in languages:
            lang_name = SUPPORTED_LANGUAGES[lang]
            segments = segments_by_lang.get(lang, [])
            lang_scratch = scratch_dir / lang
            lang_scratch.mkdir(parents=True, exist_ok=True)

            speaker_map = assign_voices_to_speakers(
                segments=segments,
                lang=lang,
                preferred_voice_id=preferred_voices.get(lang),
            )
            speaker_voice_map_by_lang[lang] = speaker_map

            timed_clips: List[Tuple[Path, float]] = []
            speech_intervals: List[Tuple[float, float]] = []

            for seg in segments:
                clean_text = seg.text.strip()
                if not clean_text:
                    processed_segments += 1
                    continue

                raw_tts_path = lang_scratch / f"seg_{seg.id:04d}_raw.mp3"
                stretched_wav_path = lang_scratch / f"seg_{seg.id:04d}_stretched.wav"
                assigned_voice = speaker_map.get(seg.speaker_id or "SPEAKER_00")

                _, was_cache_hit, seg_chars = synthesize_segment_speech(
                    client=client,
                    text=clean_text,
                    lang=lang,
                    output_mp3_path=raw_tts_path,
                    voice_id=assigned_voice,
                    speaker_gender=seg.speaker_gender,
                )
                if was_cache_hit:
                    tts_chars_cached += seg_chars
                else:
                    tts_chars_billed += seg_chars

                raw_duration = probe_audio_duration(raw_tts_path)
                target_duration = max(0.25, seg.end - seg.start)

                time_stretch_audio_segment(
                    input_audio_path=raw_tts_path,
                    output_wav_path=stretched_wav_path,
                    raw_duration=raw_duration,
                    target_duration=target_duration,
                    min_tempo=0.8,
                    max_tempo=1.3,
                )

                stretched_duration = probe_audio_duration(stretched_wav_path)
                timed_clips.append((stretched_wav_path, seg.start))
                speech_intervals.append((seg.start, seg.start + stretched_duration))
                processed_segments += 1

                if on_progress:
                    pct = int((processed_segments / total_segments_all_langs) * 100)
                    on_progress(
                        pct,
                        f"Dubbing {lang_name} ({processed_segments}/{total_segments_all_langs} segments)...",
                    )

            final_dub_mp3 = video_dir / f"dub_{lang}.mp3"

            if (
                preserve_background
                and background_stem_path is not None
                and background_stem_path.exists()
            ):
                voice_only_mp3 = lang_scratch / f"dub_{lang}_voice_only.mp3"
                assemble_dubbed_track_mp3(
                    timed_clips=timed_clips,
                    total_duration_seconds=total_duration_seconds,
                    output_mp3_path=voice_only_mp3,
                )
                mix_dub_with_ducked_background(
                    dub_voice_path=voice_only_mp3,
                    background_stem_path=background_stem_path,
                    speech_intervals=speech_intervals,
                    output_mp3_path=final_dub_mp3,
                    duck_db=settings.background_duck_db,
                )
            else:
                assemble_dubbed_track_mp3(
                    timed_clips=timed_clips,
                    total_duration_seconds=total_duration_seconds,
                    output_mp3_path=final_dub_mp3,
                )

            output_mp3_paths[lang] = final_dub_mp3

        return (
            output_mp3_paths,
            speaker_voice_map_by_lang,
            tts_chars_billed,
            tts_chars_cached,
        )
    finally:
        shutil.rmtree(scratch_dir, ignore_errors=True)
