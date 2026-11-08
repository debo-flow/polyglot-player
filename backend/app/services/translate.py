import html
import json
import logging
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional
from google.cloud import translate_v2 as translate

from app.config import SUPPORTED_LANGUAGES
from app.models import TranscriptSegment

logger = logging.getLogger(__name__)

BATCH_SIZE = 100
MAX_TRANSLATE_ATTEMPTS = 3


class TranslationError(RuntimeError):
    """Raised when Google Cloud Translation fails after all retry attempts."""


def _get_translate_client() -> translate.Client:
    return translate.Client()


def _translate_batch_with_retry(
    client: translate.Client,
    texts: List[str],
    source_lang: str,
    target_lang: str,
    max_attempts: int = MAX_TRANSLATE_ATTEMPTS,
    base_backoff_sec: float = 1.0,
) -> List[str]:
    last_exc: Optional[Exception] = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.translate(
                texts,
                source_language=source_lang,
                target_language=target_lang,
                format_="text",
            )
            if isinstance(response, dict):
                response = [response]
            return [
                html.unescape(item.get("translatedText", "")).strip()
                for item in response
            ]
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "Translate batch (%s -> %s, %d items) failed attempt %d/%d: %s",
                source_lang,
                target_lang,
                len(texts),
                attempt,
                max_attempts,
                exc,
            )
            if attempt < max_attempts:
                time.sleep(base_backoff_sec * (2 ** (attempt - 1)))

    raise TranslationError(
        f"Translation from '{source_lang}' to '{target_lang}' failed after "
        f"{max_attempts} attempts: {last_exc}"
    )


def load_cached_translations(
    cache_file: Path,
    source_lang: str,
    source_segments: List[TranscriptSegment],
) -> Optional[Dict[str, List[TranscriptSegment]]]:
    if not cache_file.exists():
        return None
    try:
        raw = json.loads(cache_file.read_text(encoding="utf-8"))
        if raw.get("source_language") != source_lang:
            return None

        segments_map = raw.get("translations", {})
        expected_ids = [seg.id for seg in source_segments]
        result: Dict[str, List[TranscriptSegment]] = {}

        for lang in SUPPORTED_LANGUAGES:
            if lang not in segments_map:
                return None
            parsed = [TranscriptSegment(**item) for item in segments_map[lang]]
            if [s.id for s in parsed] != expected_ids:
                return None
            result[lang] = parsed

        return result
    except Exception as exc:
        logger.warning("Invalid translations cache %s: %s", cache_file, exc)
        return None


def save_translations_cache(
    cache_file: Path,
    source_lang: str,
    translations: Dict[str, List[TranscriptSegment]],
) -> None:
    payload = {
        "source_language": source_lang,
        "translations": {
            lang: [seg.model_dump() for seg in segs]
            for lang, segs in translations.items()
        },
    }
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def translate_segments(
    segments: List[TranscriptSegment],
    source_language: str,
    cache_path: Optional[Path] = None,
    force_refresh: bool = False,
    on_progress: Optional[Callable[[int, str], None]] = None,
    client: Optional[translate.Client] = None,
) -> Dict[str, List[TranscriptSegment]]:
    if source_language not in SUPPORTED_LANGUAGES:
        source_language = "en"

    if cache_path and not force_refresh:
        cached = load_cached_translations(cache_path, source_language, segments)
        if cached is not None:
            if on_progress:
                on_progress(100, "Loaded translations from cache")
            return cached

    results: Dict[str, List[TranscriptSegment]] = {
        source_language: [seg.model_copy(deep=True) for seg in segments]
    }

    target_languages = [
        lang for lang in SUPPORTED_LANGUAGES.keys() if lang != source_language
    ]

    if not segments:
        for lang in target_languages:
            results[lang] = []
        if cache_path:
            save_translations_cache(cache_path, source_language, results)
        return results

    translate_client = client or _get_translate_client()
    total_batches = max(
        1,
        len(target_languages) * ((len(segments) + BATCH_SIZE - 1) // BATCH_SIZE),
    )
    completed_batches = 0

    for target_lang in target_languages:
        lang_name = SUPPORTED_LANGUAGES[target_lang]
        translated_list: List[TranscriptSegment] = []

        for start_idx in range(0, len(segments), BATCH_SIZE):
            batch = segments[start_idx : start_idx + BATCH_SIZE]
            batch_texts = [seg.text for seg in batch]

            if on_progress:
                pct = int((completed_batches / total_batches) * 100)
                on_progress(
                    pct,
                    f"Translating to {lang_name} ({start_idx + 1}-{start_idx + len(batch)} of {len(segments)})...",
                )

            translated_texts = _translate_batch_with_retry(
                client=translate_client,
                texts=batch_texts,
                source_lang=source_language,
                target_lang=target_lang,
            )

            for orig_seg, trans_text in zip(batch, translated_texts):
                translated_list.append(
                    TranscriptSegment(
                        id=orig_seg.id,
                        start=orig_seg.start,
                        end=orig_seg.end,
                        text=trans_text or orig_seg.text,
                        words=[],
                    )
                )

            completed_batches += 1
            if on_progress:
                pct = int((completed_batches / total_batches) * 100)
                on_progress(pct, f"Translated {lang_name} ({pct}%)")

        results[target_lang] = translated_list

    if cache_path:
        save_translations_cache(cache_path, source_language, results)

    return results
