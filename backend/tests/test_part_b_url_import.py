import subprocess
from pathlib import Path
import httpx
import pytest

from app.services.url_import_service import (
    UrlImportError,
    download_and_validate_url_video,
    validate_direct_video_url,
)


def _create_sample_mp4(path: Path, duration_sec: float = 2.0) -> Path:
    """Generates a tiny valid MP4 file with test video & sine audio using ffmpeg."""
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={duration_sec}:size=160x90:rate=15",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration_sec}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return path


@pytest.mark.parametrize(
    "blocked_url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.netflix.com/watch/80057281",
        "https://vimeo.com/123456789",
        "https://www.tiktok.com/@user/video/123456",
        "https://www.instagram.com/reel/abc123/",
        "https://www.hotstar.com/in/movies/sample/123",
    ],
)
def test_rejects_streaming_platforms_with_friendly_error(blocked_url: str):
    with pytest.raises(UrlImportError) as exc_info:
        validate_direct_video_url(blocked_url)
    assert "not supported" in exc_info.value.message.lower()


@pytest.mark.parametrize(
    "drm_url",
    [
        "https://cdn.example.com/stream/manifest.mpd",
        "https://cdn.example.com/hls/master.m3u8",
        "https://cdn.example.com/smooth/video.ism",
        "https://cdn.example.com/video.mp4?widevine=true&token=xyz",
    ],
)
def test_rejects_drm_and_streaming_manifests(drm_url: str):
    with pytest.raises(UrlImportError) as exc_info:
        validate_direct_video_url(drm_url)
    msg = exc_info.value.message.lower()
    assert "drm" in msg or "playlists" in msg or "manifests" in msg


@pytest.mark.anyio
async def test_rejects_html_webpage_content_type(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=b"<html><body>Not a video</body></html>",
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(UrlImportError) as exc_info:
            await download_and_validate_url_video(
                url="https://cdn.example.com/watch/clip.mp4",
                dest_dir=tmp_path,
                video_id="htmltest",
                http_client=client,
            )
        assert "text/html" in exc_info.value.message.lower()
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_rejects_url_exceeding_max_size_mb(tmp_path: Path):
    # Simulate a response declaring 600 MB when max_size_mb is 500 MB
    six_hundred_mb = str(600 * 1024 * 1024)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "content-type": "video/mp4",
                "content-length": six_hundred_mb,
            },
            content=b"0000",
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(UrlImportError) as exc_info:
            await download_and_validate_url_video(
                url="https://cdn.example.com/movies/huge_file.mp4",
                dest_dir=tmp_path,
                video_id="sizetest",
                max_size_mb=500,
                http_client=client,
            )
        assert exc_info.value.status_code == 413
        assert "500 mb" in exc_info.value.message.lower()
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_rejects_video_exceeding_duration_limit(tmp_path: Path):
    sample_mp4 = _create_sample_mp4(tmp_path / "source.mp4", duration_sec=4.0)
    mp4_bytes = sample_mp4.read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "video/mp4"},
            content=mp4_bytes,
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        # Set max_duration_minutes=0 (0 seconds) to trigger duration cap on a 4s video
        with pytest.raises(UrlImportError) as exc_info:
            await download_and_validate_url_video(
                url="https://cdn.example.com/videos/too_long.mp4",
                dest_dir=tmp_path / "out",
                video_id="durtest",
                max_size_mb=500,
                max_duration_minutes=0,
                http_client=client,
            )
        assert "exceeds" in exc_info.value.message.lower()
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_valid_direct_mp4_url_downloads_and_passes_validation(tmp_path: Path):
    sample_mp4 = _create_sample_mp4(tmp_path / "valid_sample.mp4", duration_sec=2.0)
    mp4_bytes = sample_mp4.read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "content-type": "video/mp4",
                "content-length": str(len(mp4_bytes)),
            },
            content=mp4_bytes,
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        saved_path, title, duration = await download_and_validate_url_video(
            url="https://cdn.example.com/media/hindi_lecture_clip.mp4",
            dest_dir=tmp_path / "job_01",
            video_id="job_01",
            max_size_mb=500,
            max_duration_minutes=30,
            http_client=client,
        )
        assert saved_path.exists()
        assert saved_path.name == "original.mp4"
        assert title == "hindi lecture clip"
        assert 1.5 <= duration <= 2.5
    finally:
        await client.aclose()
