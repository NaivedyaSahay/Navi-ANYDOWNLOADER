"""Unit and integration tests for Universal Media Downloader API."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.media import RESTRICTED_MEDIA_MESSAGE
from app.ratelimit import download_rate_limiter, info_rate_limiter

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_rate_limiters() -> None:
    info_rate_limiter.reset()
    download_rate_limiter.reset()


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/video.mp4",
        "javascript:alert(1)",
        "http://localhost:8000/test",
        "http://127.0.0.1/admin",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "http://192.168.1.1/router",
        "http://user:pass@youtube.com/watch?v=123",
    ],
)
def test_ssrf_and_scheme_validation_blocks_unsafe_urls(bad_url: str) -> None:
    resp = client.post("/api/info", json={"url": bad_url})
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == "invalid_url"


@pytest.mark.parametrize(
    "ytdlp_error",
    [
        "ERROR: [youtube] xyz: Private video. Sign in if you've been granted access",
        "ERROR: [instagram] abc: Login required to access this media",
        "ERROR: [youtube] xyz: Sign in to confirm your age",
        "ERROR: This video is DRM protected (Widevine)",
        "HTTP Error 403: Forbidden",
    ],
)
def test_restricted_media_returns_golden_rule_message(ytdlp_error: str) -> None:
    with patch("app.media.validate_public_url", return_value="https://example.com/v/1"), patch(
        "app.media.yt_dlp.YoutubeDL"
    ) as mock_ydl_cls:
        mock_ydl = MagicMock()
        mock_ydl.extract_info.side_effect = Exception(ytdlp_error)
        mock_ydl_cls.return_value.__enter__.return_value = mock_ydl

        resp = client.post("/api/info", json={"url": "https://example.com/v/1"})
        assert resp.status_code == 403
        assert resp.json()["detail"] == RESTRICTED_MEDIA_MESSAGE


def test_info_handles_vertical_mobile_video_and_audio_estimates() -> None:
    fake_info = {
        "title": "Vertical Short: Test / Clip?",
        "thumbnail": "https://cdn.example.com/thumb.jpg",
        "duration": 60,
        "webpage_url": "https://www.tiktok.com/@user/video/123",
        "extractor_key": "TikTok",
        "formats": [
            {
                "format_id": "v1080",
                "ext": "mp4",
                "vcodec": "h264",
                "acodec": "none",
                "width": 1080,
                "height": 1920,
                "tbr": 2500,
                "protocol": "https",
                "url": "https://cdn.example.com/v1080.mp4",
            },
            {
                "format_id": "v720",
                "ext": "mp4",
                "vcodec": "h264",
                "acodec": "aac",
                "width": 720,
                "height": 1280,
                "tbr": 1200,
                "protocol": "https",
                "url": "https://cdn.example.com/v720.mp4",
            },
            {
                "format_id": "a128",
                "ext": "m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "abr": 128,
                "protocol": "https",
                "url": "https://cdn.example.com/a128.m4a",
            },
        ],
    }

    with patch("app.media.validate_public_url", return_value="https://www.tiktok.com/@user/video/123"), patch(
        "app.media.yt_dlp.YoutubeDL"
    ) as mock_ydl_cls:
        mock_ydl = MagicMock()
        mock_ydl.extract_info.return_value = fake_info
        mock_ydl_cls.return_value.__enter__.return_value = mock_ydl

        resp = client.post("/api/info", json={"url": "https://www.tiktok.com/@user/video/123"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["source_domain"] == "tiktok.com"
        assert data["duration_text"] == "1:00"
        assert data["is_audio_only_source"] is False
        qualities = [r["quality"] for r in data["video_options"]["resolutions"]]
        assert qualities == ["1080p", "720p"]
        # 720p MP4 should be marked direct progressive
        res_720 = next(r for r in data["video_options"]["resolutions"] if r["quality"] == "720p")
        assert res_720["formats"]["mp4"]["direct"] is True
        assert data["audio_options"]["formats"] == ["mp3", "m4a", "wav", "opus"]
        assert data["audio_options"]["bitrates"] == ["320kbps", "192kbps", "128kbps"]


def test_download_temp_file_streams_and_cleans_up() -> None:
    tmp_file = Path(tempfile.gettempdir()) / "test_cleanup_dummy.mp3"
    tmp_file.write_bytes(b"ID3DUMMYAUDIOBYTES")

    from app.media import TempFilePlan

    plan = TempFilePlan(
        file_path=str(tmp_file),
        cleanup_glob=str(tmp_file),
        filename="Sample Song.mp3",
        media_type="audio/mpeg",
        content_length=tmp_file.stat().st_size,
    )

    with patch("app.main.prepare_download", return_value=plan):
        resp = client.get(
            "/api/download",
            params={
                "url": "https://example.com/song",
                "mode": "audio",
                "format": "mp3",
                "quality": "320kbps",
            },
        )
        assert resp.status_code == 200
        assert resp.content == b"ID3DUMMYAUDIOBYTES"
        assert "attachment;" in resp.headers["content-disposition"]
        assert "Sample Song.mp3" in resp.headers["content-disposition"]
        # Temp file must be deleted after streaming finishes
        assert not os.path.exists(tmp_file)


def test_info_rate_limiter_enforces_limit() -> None:
    from app.ratelimit import SlidingWindowRateLimiter

    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)
    assert limiter.check("1.2.3.4")[0] is True
    assert limiter.check("1.2.3.4")[0] is True
    allowed, retry_after = limiter.check("1.2.3.4")
    assert allowed is False
    assert retry_after >= 1
    assert limiter.check("5.6.7.8")[0] is True

