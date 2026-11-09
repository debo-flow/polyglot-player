import ipaddress
import logging
import re
from pathlib import Path
from typing import Tuple
from urllib.parse import unquote, urlparse
import httpx

from app.config import ALLOWED_VIDEO_EXTENSIONS, settings
from app.services.ffmpeg_service import (
    FFmpegError,
    inspect_video_for_drm_and_duration,
)

logger = logging.getLogger(__name__)

# Platforms that forbid scraping/downloading or require proprietary DRM/extractors
FORBIDDEN_STREAMING_DOMAINS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "netflix.com",
    "www.netflix.com",
    "vimeo.com",
    "www.vimeo.com",
    "player.vimeo.com",
    "dailymotion.com",
    "www.dailymotion.com",
    "twitch.tv",
    "www.twitch.tv",
    "tiktok.com",
    "www.tiktok.com",
    "vm.tiktok.com",
    "instagram.com",
    "www.instagram.com",
    "facebook.com",
    "www.facebook.com",
    "fb.watch",
    "primevideo.com",
    "www.primevideo.com",
    "hotstar.com",
    "www.hotstar.com",
    "disneyplus.com",
    "www.disneyplus.com",
    "jiocinema.com",
    "www.jiocinema.com",
    "sonyliv.com",
    "www.sonyliv.com",
    "zee5.com",
    "www.zee5.com",
    "hulu.com",
    "www.hulu.com",
    "tv.apple.com",
}

# Streaming manifests & DRM container extensions that are rejected
DRM_OR_MANIFEST_EXTENSIONS = {
    ".mpd",
    ".m3u8",
    ".ism",
    ".ismv",
    ".isma",
    ".f4m",
    ".wv",
    ".wvm",
}

CONTENT_TYPE_TO_EXT = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/x-m4v": ".m4v",
    "video/webm": ".webm",
    "video/x-matroska": ".mkv",
}


class UrlImportError(ValueError):
    """Raised with a user-friendly message when a URL is unsupported, DRM-protected, or exceeds limits."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _is_forbidden_domain(hostname: str) -> bool:
    host = hostname.lower().strip(".")
    if host in FORBIDDEN_STREAMING_DOMAINS:
        return True
    for domain in FORBIDDEN_STREAMING_DOMAINS:
        if host.endswith("." + domain):
            return True
    return False


def _check_ssrf_host(hostname: str) -> None:
    """Blocks loopback, link-local, and private IP literals unless explicitly disabled in tests."""
    if not settings.block_private_url_ips:
        return
    lower = hostname.lower()
    if lower in {"localhost", "0.0.0.0"} or lower.endswith(".local"):
        raise UrlImportError(
            "Local network URLs are not allowed. Please provide a publicly accessible direct video link."
        )
    try:
        ip = ipaddress.ip_address(lower)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise UrlImportError(
                "Private or loopback IP addresses are not permitted for URL import."
            )
    except ValueError:
        # Standard domain hostname
        pass


def validate_direct_video_url(url: str) -> Tuple[str, str]:
    """
    Validates that `url` is a syntactically valid HTTP(S) URL, is not from a
    restricted streaming platform, and does not point to a DRM/streaming manifest.
    Returns `(normalized_url, inferred_extension_or_empty)`.
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise UrlImportError("Please enter a valid video URL.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise UrlImportError(
            "Invalid URL format. Only direct http:// or https:// video links are supported."
        )

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise UrlImportError("Could not determine the host from the provided URL.")

    _check_ssrf_host(hostname)

    if _is_forbidden_domain(hostname):
        raise UrlImportError(
            f"Links from '{hostname}' are not supported. Streaming platforms and "
            "DRM-protected sites cannot be imported. Please provide a direct link "
            "to an unencrypted video file (such as an .mp4 or .mov file)."
        )

    path_unquoted = unquote(parsed.path or "")
    ext = Path(path_unquoted).suffix.lower()

    if ext in DRM_OR_MANIFEST_EXTENSIONS:
        raise UrlImportError(
            f"Streaming playlists and DRM manifests ('{ext}') are not supported. "
            "Please provide a direct link to a standalone video file (.mp4, .mov, .webm, .mkv)."
        )

    query_lower = (parsed.query or "").lower()
    if any(
        drm_key in query_lower
        for drm_key in ("widevine", "playready", "fairplay", "cenc", "drm_token")
    ):
        raise UrlImportError(
            "This link appears to be DRM-protected. Encrypted videos cannot be imported."
        )

    if ext and ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise UrlImportError(
            f"Unsupported file extension '{ext}' in URL. Supported direct video formats: "
            f"{', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}."
        )

    return cleaned, ext


def _derive_title_from_url(url: str, fallback_id: str) -> str:
    parsed = urlparse(url)
    stem = Path(unquote(parsed.path or "")).stem
    cleaned = re.sub(r"[_-]+", " ", stem).strip()
    return cleaned if cleaned else f"Imported Video {fallback_id}"


async def download_and_validate_url_video(
    url: str,
    dest_dir: Path,
    video_id: str,
    max_size_mb: int = settings.max_url_import_size_mb,
    max_duration_minutes: int = settings.max_video_duration_minutes,
    http_client: httpx.AsyncClient | None = None,
) -> Tuple[Path, str, float]:
    """
    Streams a direct video URL to `dest_dir/original.{ext}` while enforcing:
      1. Content-Type & manifest/DRM checks
      2. Max file size limit (`max_size_mb`, default 500 MB) via both Content-Length and byte counter
      3. `ffprobe` container verification, DRM encryption rejection, and max duration (`max_duration_minutes`, default 30 min)

    Returns `(saved_video_path, derived_title, duration_seconds)`.
    """
    normalized_url, url_ext = validate_direct_video_url(url)
    max_bytes = max_size_mb * 1024 * 1024
    max_duration_seconds = float(max_duration_minutes * 60)

    dest_dir.mkdir(parents=True, exist_ok=True)
    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(connect=15.0, read=60.0, write=30.0, pool=15.0),
    )

    temp_path = dest_dir / "downloading.part"
    try:
        async with client.stream("GET", normalized_url) as response:
            # Re-validate final redirected URL in case a shortlink redirected to a streaming site
            final_url = str(response.url)
            validate_direct_video_url(final_url)

            if response.status_code >= 400:
                raise UrlImportError(
                    f"Could not download video (server returned HTTP {response.status_code}). "
                    "Make sure the link is publicly accessible.",
                    status_code=400,
                )

            content_type = (
                response.headers.get("content-type", "")
                .split(";")[0]
                .strip()
                .lower()
            )

            # Reject HTML web pages or DASH/HLS manifests
            if content_type in {
                "text/html",
                "application/xhtml+xml",
                "application/dash+xml",
                "application/vnd.apple.mpegurl",
                "application/x-mpegurl",
                "audio/mpegurl",
            }:
                raise UrlImportError(
                    f"The URL returned '{content_type}' instead of a direct video file. "
                    "Web pages, HLS/DASH streams, and DRM links are not supported."
                )

            content_length_hdr = response.headers.get("content-length")
            if content_length_hdr and content_length_hdr.isdigit():
                declared_bytes = int(content_length_hdr)
                if declared_bytes > max_bytes:
                    size_mb = declared_bytes / (1024 * 1024)
                    raise UrlImportError(
                        f"Remote video is {size_mb:.1f} MB, which exceeds the {max_size_mb} MB limit.",
                        status_code=413,
                    )

            resolved_ext = url_ext or CONTENT_TYPE_TO_EXT.get(content_type, ".mp4")
            if resolved_ext not in ALLOWED_VIDEO_EXTENSIONS:
                resolved_ext = ".mp4"

            downloaded_bytes = 0
            with temp_path.open("wb") as out_file:
                async for chunk in response.aiter_bytes(chunk_size=1024 * 512):
                    downloaded_bytes += len(chunk)
                    if downloaded_bytes > max_bytes:
                        raise UrlImportError(
                            f"Download aborted: video exceeds the maximum allowed size of {max_size_mb} MB.",
                            status_code=413,
                        )
                    out_file.write(chunk)

        if downloaded_bytes < 1024:
            raise UrlImportError(
                "Downloaded file is empty or too small to be a valid video."
            )

        final_path = dest_dir / f"original{resolved_ext}"
        temp_path.replace(final_path)

        # Inspect container via ffprobe for DRM encryption & duration limit
        try:
            duration_sec, is_encrypted = inspect_video_for_drm_and_duration(final_path)
        except FFmpegError as exc:
            final_path.unlink(missing_ok=True)
            raise UrlImportError(
                "The linked file is not a valid or readable video container."
            ) from exc

        if is_encrypted:
            final_path.unlink(missing_ok=True)
            raise UrlImportError(
                "This video file contains DRM or encrypted media streams and cannot be processed."
            )

        if duration_sec > max_duration_seconds:
            final_path.unlink(missing_ok=True)
            dur_min = duration_sec / 60.0
            raise UrlImportError(
                f"Video duration is {dur_min:.1f} minutes, which exceeds the {max_duration_minutes}-minute maximum limit."
            )

        title = _derive_title_from_url(final_url, video_id)
        return final_path, title, duration_sec

    except UrlImportError:
        temp_path.unlink(missing_ok=True)
        raise
    except httpx.RequestError as exc:
        temp_path.unlink(missing_ok=True)
        raise UrlImportError(
            f"Network error while fetching the video URL: {exc}"
        ) from exc
    finally:
        if owns_client:
            await client.aclose()
