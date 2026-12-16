"""Media metadata extraction and download/transcoding orchestration via yt-dlp & ffmpeg."""

from __future__ import annotations

import glob
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import yt_dlp

from .progress import progress_tracker
from .security import sanitize_filename, validate_public_url

RESTRICTED_MEDIA_MESSAGE = (
    "This media is private or restricted. Only publicly accessible links are supported."
)

SUPPORTED_VIDEO_CONTAINERS = ("mp4", "webm")
STANDARD_VIDEO_TIERS = (2160, 1440, 1080, 720, 480, 360, 240)
PRIMARY_DISPLAY_TIERS = (1080, 720, 480, 360)

SUPPORTED_AUDIO_FORMATS = ("mp3", "m4a", "wav", "opus")
SUPPORTED_AUDIO_BITRATES = (320, 192, 128)

RESTRICTED_KEYWORDS = (
    "private",
    "login",
    "log in",
    "logged in",
    "sign in",
    "signin",
    "cookies",
    "authentication",
    "authenticate",
    "members-only",
    "members only",
    "subscribers only",
    "join this channel",
    "confirm your age",
    "age-restricted",
    "age restricted",
    "age gate",
    "mature",
    "nsfw",
    "drm",
    "widevine",
    "fairplay",
    "playready",
    "protected",
    "unauthorized",
    "http error 401",
    "http error 403",
    "forbidden",
    "restricted",
    "paywall",
    "purchase",
    "rent",
    "not available in your country",
    "geo",
    "blocked",
    "account",
    "password",
    "not a bot",
    "only available to",
)

UNAVAILABLE_KEYWORDS = (
    "video unavailable",
    "unavailable",
    "copyright",
    "removed",
    "terminated",
    "deleted",
)


class RestrictedMediaError(Exception):
    """Raised when media is private, login-walled, age-gated, or DRM-protected."""


class UnsupportedMediaError(Exception):
    """Raised when URL has no extractable/supported media formats."""


class MediaExtractionError(Exception):
    """Raised when extraction or processing fails unexpectedly."""


@dataclass
class DirectStreamPlan:
    """Plan for zero-disk direct progressive HTTP streaming."""

    url: str
    headers: dict[str, str]
    filename: str
    media_type: str
    content_length: int | None


@dataclass
class TempFilePlan:
    """Plan for a temporary merged/transcoded file on disk to stream & clean up."""

    file_path: str
    cleanup_glob: str
    filename: str
    media_type: str
    content_length: int


def find_ffmpeg() -> str | None:
    """Locate ffmpeg binary on PATH, or optional imageio-ffmpeg fallback."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _base_ydl_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 2,
        "fragment_retries": 2,
        "allow_unplayable_formats": False,
        "nocheckcertificate": False,
        "geo_bypass": False,
    }
    ffmpeg_path = find_ffmpeg()
    if ffmpeg_path:
        opts["ffmpeg_location"] = ffmpeg_path
    return opts


def _classify_ytdlp_error(exc: Exception) -> Exception:
    msg = str(exc) or ""
    lowered = msg.lower()
    if any(kw in lowered for kw in RESTRICTED_KEYWORDS) or any(
        kw in lowered for kw in UNAVAILABLE_KEYWORDS
    ):
        return RestrictedMediaError(RESTRICTED_MEDIA_MESSAGE)
    if "unsupported url" in lowered or "is not a valid url" in lowered:
        return UnsupportedMediaError(
            "Unsupported URL or no public downloadable media found at this link."
        )
    if "no video formats" in lowered or "requested format is not available" in lowered:
        return UnsupportedMediaError(
            "Requested format is not available for this media."
        )
    return MediaExtractionError(
        "Failed to extract media from this URL. Please try again or check the link."
    )


def _format_duration(seconds: float | int | None) -> str | None:
    if seconds is None or seconds < 0:
        return None
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _format_size(num_bytes: int | float | None) -> str | None:
    if not num_bytes or num_bytes <= 0:
        return None
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit in ("B", "KB"):
                return f"~{int(round(size))} {unit}"
            return f"~{size:.1f} {unit}"
        size /= 1024.0
    return None


def _effective_resolution(fmt: dict[str, Any]) -> int | None:
    """Return short-edge resolution so vertical mobile videos (1080x1920) map to 1080p."""
    height = fmt.get("height")
    width = fmt.get("width")
    if isinstance(height, (int, float)) and isinstance(width, (int, float)) and height > 0 and width > 0:
        return int(min(width, height))
    if isinstance(height, (int, float)) and height > 0:
        return int(height)
    return None


def _snap_to_tier(res: int) -> int:
    """Map an actual short-edge pixel dimension to a standard display tier."""
    if res >= 2000:
        return 2160
    if res >= 1350:
        return 1440
    if res >= 980:
        return 1080
    if res >= 660:
        return 720
    if res >= 430:
        return 480
    if res >= 310:
        return 360
    return 240


def _estimate_format_bytes(fmt: dict[str, Any], duration: float | None) -> int | None:
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    if isinstance(size, (int, float)) and size > 0:
        return int(size)
    tbr = fmt.get("tbr") or fmt.get("vbr") or fmt.get("abr")
    if isinstance(tbr, (int, float)) and tbr > 0 and duration and duration > 0:
        # yt-dlp bitrates are in kilobits per second
        return int((tbr * 1000.0 / 8.0) * duration)
    return None


def _estimate_audio_bytes(fmt: str, bitrate_kbps: int, duration: float | None) -> int | None:
    if not duration or duration <= 0:
        return None
    if fmt == "wav":
        # 16-bit 44.1kHz stereo PCM (~1411.2 kbps)
        return int(duration * 176400)
    return int((bitrate_kbps * 1000.0 / 8.0) * duration * 1.02)


def _pick_thumbnail(info: dict[str, Any]) -> str | None:
    thumb = info.get("thumbnail")
    if isinstance(thumb, str) and thumb.startswith(("http://", "https://")):
        return thumb
    thumbnails = info.get("thumbnails") or []
    for item in reversed(thumbnails):
        url = item.get("url") if isinstance(item, dict) else None
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            return url
    return None


def _unwrap_info(info: dict[str, Any] | None) -> dict[str, Any]:
    if not info:
        raise UnsupportedMediaError("No metadata could be extracted for this URL.")
    if info.get("_type") == "playlist" or "entries" in info:
        entries = [e for e in (info.get("entries") or []) if isinstance(e, dict)]
        if not entries:
            raise UnsupportedMediaError("No public media entries found at this link.")
        info = entries[0]

    availability = (info.get("availability") or "").lower()
    if availability in {"private", "premium_only", "subscriber_only", "needs_auth"}:
        raise RestrictedMediaError(RESTRICTED_MEDIA_MESSAGE)

    formats = info.get("formats") or []
    if formats:
        playable = [f for f in formats if not f.get("has_drm")]
        if not playable:
            raise RestrictedMediaError(RESTRICTED_MEDIA_MESSAGE)
    elif info.get("drm"):
        raise RestrictedMediaError(RESTRICTED_MEDIA_MESSAGE)

    return info


def _clean_domain(url: str) -> str:
    hostname = (urlparse(url).hostname or "").lower()
    if hostname.startswith("www."):
        hostname = hostname[4:]
    if hostname.startswith("m."):
        hostname = hostname[2:]
    return hostname or "web"


def _usable_formats(info: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Partition formats into (progressive, video_only, audio_only)."""
    raw_formats = info.get("formats") or []
    progressive: list[dict[str, Any]] = []
    video_only: list[dict[str, Any]] = []
    audio_only: list[dict[str, Any]] = []

    for f in raw_formats:
        if not isinstance(f, dict) or f.get("has_drm"):
            continue
        ext = (f.get("ext") or "").lower()
        protocol = (f.get("protocol") or "").lower()
        if ext == "mhtml" or protocol == "mhtml":
            continue
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        if vcodec == "none" and acodec == "none":
            continue
        if vcodec != "none" and acodec != "none":
            progressive.append(f)
        elif vcodec != "none":
            video_only.append(f)
        elif acodec != "none":
            audio_only.append(f)

    # Fallback when extractor puts a single direct format at top level
    if not progressive and not video_only and not audio_only and info.get("url"):
        single = {
            "format_id": info.get("format_id") or "best",
            "url": info.get("url"),
            "ext": info.get("ext") or "mp4",
            "vcodec": info.get("vcodec") or "unknown",
            "acodec": info.get("acodec") or "unknown",
            "width": info.get("width"),
            "height": info.get("height"),
            "tbr": info.get("tbr"),
            "filesize": info.get("filesize") or info.get("filesize_approx"),
            "protocol": info.get("protocol") or "https",
            "http_headers": info.get("http_headers") or {},
        }
        if single["vcodec"] == "none":
            audio_only.append(single)
        else:
            progressive.append(single)

    return progressive, video_only, audio_only


def _best_audio_stream(audio_only: list[dict[str, Any]], container: str) -> dict[str, Any] | None:
    if not audio_only:
        return None
    preferred_exts = ("m4a", "mp4", "aac") if container == "mp4" else ("webm", "opus")

    def score(f: dict[str, Any]) -> tuple[int, float]:
        ext = (f.get("ext") or "").lower()
        ext_match = 1 if ext in preferred_exts else 0
        abr = float(f.get("abr") or f.get("tbr") or 0)
        return (ext_match, abr)

    return max(audio_only, key=score)


def _select_video_streams_for_tier(
    progressive: list[dict[str, Any]],
    video_only: list[dict[str, Any]],
    audio_only: list[dict[str, Any]],
    tier: int,
    container: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, bool]:
    """
    Pick best video stream (and optional audio stream) for (tier, container).
    Returns (video_fmt, audio_fmt_or_None, is_direct_progressive).
    """
    all_video = progressive + video_only

    def tier_candidates(streams: list[dict[str, Any]]) -> list[dict[str, Any]]:
        exact = []
        for f in streams:
            res = _effective_resolution(f)
            if res is not None and _snap_to_tier(res) == tier:
                exact.append(f)
        return exact

    # Check if there is a direct progressive stream matching exact tier & container
    prog_exact = [
        f
        for f in tier_candidates(progressive)
        if (f.get("ext") or "").lower() == container
        and (f.get("protocol") or "").lower() in {"http", "https"}
        and isinstance(f.get("url"), str)
        and f["url"].startswith(("http://", "https://"))
    ]
    if prog_exact:
        best_prog = max(prog_exact, key=lambda f: float(f.get("tbr") or 0))
        return best_prog, None, True

    # Otherwise pick the best video stream for this tier (preferring matching container)
    candidates = tier_candidates(all_video)
    if not candidates:
        # Fall back to closest stream <= tier
        le_streams = [
            f
            for f in all_video
            if (_effective_resolution(f) or 0) <= tier
        ]
        candidates = le_streams or all_video

    if not candidates:
        return None, None, False

    def vid_score(f: dict[str, Any]) -> tuple[int, int, int, float]:
        res = _effective_resolution(f) or 0
        snapped = _snap_to_tier(res) if res else 0
        tier_match = 1 if snapped == tier else 0
        ext = (f.get("ext") or "").lower()
        ext_match = 1 if ext == container else 0
        has_audio = 1 if (f.get("acodec") or "none") != "none" else 0
        tbr = float(f.get("tbr") or f.get("vbr") or 0)
        return (tier_match, ext_match, has_audio, tbr)

    best_vid = max(candidates, key=vid_score)
    if (best_vid.get("acodec") or "none") != "none":
        # Progressive stream in a different container or protocol (will remux via ffmpeg)
        return best_vid, None, False

    best_aud = _best_audio_stream(audio_only, container)
    return best_vid, best_aud, False


def extract_media_info(raw_url: str) -> dict[str, Any]:
    """Extract sanitized metadata and format/quality options for a public URL."""
    url = validate_public_url(raw_url)
    opts = _base_ydl_opts()

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise _classify_ytdlp_error(exc) from exc

    info = _unwrap_info(info)
    progressive, video_only, audio_only = _usable_formats(info)
    all_video = progressive + video_only

    if not all_video and not audio_only:
        raise UnsupportedMediaError(
            "No downloadable video or audio streams were found at this link."
        )

    duration = info.get("duration")
    if isinstance(duration, (int, float)) and duration > 0:
        duration_val: float | None = float(duration)
    else:
        duration_val = None

    title = sanitize_filename(info.get("title") or "Untitled Media", fallback="Untitled Media")
    thumbnail = _pick_thumbnail(info)
    source_domain = _clean_domain(info.get("webpage_url") or url)
    is_audio_only_source = len(all_video) == 0

    # Determine available video resolution tiers
    discovered_tiers: set[int] = set()
    for f in all_video:
        res = _effective_resolution(f)
        if res:
            discovered_tiers.add(_snap_to_tier(res))

    if not all_video:
        ordered_tiers: list[int] = []
    elif not discovered_tiers:
        # Some extractors omit width/height on a single progressive stream
        ordered_tiers = [720]
    else:
        max_tier = max(discovered_tiers)
        # Include discovered standard tiers, prioritizing 1080/720/480/360 + higher if available
        ordered_tiers = sorted(discovered_tiers, reverse=True)
        # If source has a single high stream (e.g. 1080p progressive) and user wants lower,
        # keep discovered tiers only so sizes/resolutions stay honest; if none of 1080..360 matched, keep discovered.
        if max_tier > 1080:
            # Keep 2160/1440 along with 1080..360
            ordered_tiers = [t for t in STANDARD_VIDEO_TIERS if t in discovered_tiers]
        else:
            ordered_tiers = [t for t in STANDARD_VIDEO_TIERS if t in discovered_tiers]

    resolutions_payload: list[dict[str, Any]] = []
    for tier in ordered_tiers:
        container_map: dict[str, Any] = {}
        for container in SUPPORTED_VIDEO_CONTAINERS:
            vid_fmt, aud_fmt, is_direct = _select_video_streams_for_tier(
                progressive, video_only, audio_only, tier, container
            )
            est_bytes: int | None = None
            if vid_fmt:
                v_bytes = _estimate_format_bytes(vid_fmt, duration_val)
                a_bytes = _estimate_format_bytes(aud_fmt, duration_val) if aud_fmt else 0
                if v_bytes is not None:
                    est_bytes = v_bytes + (a_bytes or 0)
                    if container == "webm" and (vid_fmt.get("ext") or "").lower() != "webm":
                        est_bytes = int(est_bytes * 0.92)
            container_map[container] = {
                "size_bytes": est_bytes,
                "size_label": _format_size(est_bytes) or "Size varies",
                "direct": is_direct,
            }
        resolutions_payload.append(
            {
                "quality": f"{tier}p",
                "height": tier,
                "formats": container_map,
            }
        )

    audio_estimates: dict[str, dict[str, Any]] = {}
    for fmt in SUPPORTED_AUDIO_FORMATS:
        audio_estimates[fmt] = {}
        for br in SUPPORTED_AUDIO_BITRATES:
            est = _estimate_audio_bytes(fmt, br, duration_val)
            audio_estimates[fmt][f"{br}kbps"] = {
                "size_bytes": est,
                "size_label": _format_size(est) or "Size varies",
            }

    return {
        "title": title,
        "thumbnail": thumbnail,
        "duration": duration_val,
        "duration_text": _format_duration(duration_val),
        "source_domain": source_domain,
        "extractor": info.get("extractor_key") or info.get("extractor") or source_domain,
        "is_audio_only_source": is_audio_only_source,
        "video_options": {
            "containers": list(SUPPORTED_VIDEO_CONTAINERS),
            "resolutions": resolutions_payload,
        },
        "audio_options": {
            "formats": list(SUPPORTED_AUDIO_FORMATS),
            "bitrates": [f"{b}kbps" for b in SUPPORTED_AUDIO_BITRATES],
            "estimates": audio_estimates,
        },
    }


def _media_type_for_ext(ext: str, mode: str) -> str:
    ext = ext.lower()
    if mode == "audio":
        return {
            "mp3": "audio/mpeg",
            "m4a": "audio/mp4",
            "wav": "audio/wav",
            "opus": "audio/opus",
        }.get(ext, "application/octet-stream")
    return {
        "mp4": "video/mp4",
        "webm": "video/webm",
    }.get(ext, "application/octet-stream")


def _parse_video_quality(quality: str) -> int:
    cleaned = quality.lower().strip().rstrip("p")
    try:
        val = int(cleaned)
    except ValueError:
        return 720
    return val if val in STANDARD_VIDEO_TIERS else 720


def _parse_audio_bitrate(quality: str) -> int:
    cleaned = quality.lower().strip().replace("kbps", "").strip()
    try:
        val = int(cleaned)
    except ValueError:
        return 192
    return val if val in SUPPORTED_AUDIO_BITRATES else 192


def prepare_download(
    raw_url: str,
    mode: str,
    fmt: str,
    quality: str,
    job_id: str | None = None,
    force_temp: bool = False,
) -> DirectStreamPlan | TempFilePlan:
    """Resolve direct progressive stream or download/merge/transcode to temp file."""
    url = validate_public_url(raw_url)
    norm_mode = mode.lower().strip()
    norm_fmt = fmt.lower().strip()

    if norm_mode not in {"video", "audio"}:
        raise UnsupportedMediaError("Mode must be either 'video' or 'audio'.")

    if norm_mode == "video":
        if norm_fmt not in SUPPORTED_VIDEO_CONTAINERS:
            raise UnsupportedMediaError("Supported video formats are MP4 and WEBM.")
        target_tier = _parse_video_quality(quality)
    else:
        if norm_fmt not in SUPPORTED_AUDIO_FORMATS:
            raise UnsupportedMediaError("Supported audio formats are MP3, M4A, WAV, and OPUS.")
        target_bitrate = _parse_audio_bitrate(quality)

    progress_tracker.update(
        job_id,
        stage="extracting",
        percent=None,
        message="Fetching stream details...",
    )

    info_opts = _base_ydl_opts()
    try:
        with yt_dlp.YoutubeDL(info_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        err = _classify_ytdlp_error(exc)
        progress_tracker.update(job_id, stage="error", message=str(err), error=str(err))
        raise err from exc

    info = _unwrap_info(info)
    progressive, video_only, audio_only = _usable_formats(info)
    title_stem = sanitize_filename(info.get("title") or "media", fallback="media")
    download_filename = f"{title_stem}.{norm_fmt}"

    # Check if we can stream directly without touching disk
    if norm_mode == "video" and not force_temp:
        vid_fmt, aud_fmt, is_direct = _select_video_streams_for_tier(
            progressive, video_only, audio_only, target_tier, norm_fmt
        )
        if is_direct and vid_fmt and isinstance(vid_fmt.get("url"), str):
            try:
                validated_direct_url = validate_public_url(vid_fmt["url"])
                raw_headers = vid_fmt.get("http_headers") or {}
                safe_headers = {
                    str(k): str(v)
                    for k, v in raw_headers.items()
                    if isinstance(k, str) and isinstance(v, str)
                }
                size = vid_fmt.get("filesize") or vid_fmt.get("filesize_approx")
                content_len = int(size) if isinstance(size, (int, float)) and size > 0 else None
                progress_tracker.update(
                    job_id,
                    stage="streaming",
                    percent=None,
                    message="Streaming directly to your device...",
                )
                return DirectStreamPlan(
                    url=validated_direct_url,
                    headers=safe_headers,
                    filename=download_filename,
                    media_type=_media_type_for_ext(norm_fmt, "video"),
                    content_length=content_len,
                )
            except Exception:
                # Fall through to yt-dlp temp file preparation if direct URL fails validation
                pass

    # Path B: yt-dlp + ffmpeg into /tmp/<uuid>.<ext>
    ffmpeg_path = find_ffmpeg()
    if not ffmpeg_path and (norm_mode == "audio" or (video_only and not progressive)):
        err = MediaExtractionError(
            "FFmpeg is required on the server to merge or convert this format."
        )
        progress_tracker.update(job_id, stage="error", message=str(err), error=str(err))
        raise err

    file_uuid = str(uuid.uuid4())
    temp_dir = tempfile.gettempdir()
    out_tmpl = os.path.join(temp_dir, f"{file_uuid}.%(ext)s")
    cleanup_glob = os.path.join(temp_dir, f"{file_uuid}*")

    dl_opts = _base_ydl_opts()
    dl_opts["outtmpl"] = out_tmpl

    if norm_mode == "video":
        if not (progressive or video_only):
            err = UnsupportedMediaError("No video streams available for this link.")
            progress_tracker.update(job_id, stage="error", message=str(err), error=str(err))
            raise err

        vid_fmt, aud_fmt, _ = _select_video_streams_for_tier(
            progressive, video_only, audio_only, target_tier, norm_fmt
        )
        if vid_fmt and vid_fmt.get("format_id"):
            if aud_fmt and aud_fmt.get("format_id"):
                dl_opts["format"] = f"{vid_fmt['format_id']}+{aud_fmt['format_id']}"
            else:
                dl_opts["format"] = str(vid_fmt["format_id"])
        else:
            dl_opts["format"] = f"bestvideo[height<={target_tier}]+bestaudio/best[height<={target_tier}]/best"

        dl_opts["merge_output_format"] = norm_fmt
        # Ensure output container strictly matches requested MP4 or WEBM
        postprocessors: list[dict[str, Any]] = [
            {
                "key": "FFmpegVideoConvertor",
                "preferedformat": norm_fmt,
            }
        ]
        dl_opts["postprocessors"] = postprocessors
        if norm_fmt == "mp4" and aud_fmt and (aud_fmt.get("ext") or "").lower() not in {"m4a", "mp4", "aac"}:
            # Transcode non-AAC audio (e.g. Opus) to AAC while stream-copying video for broad MP4 compatibility
            dl_opts["postprocessor_args"] = {
                "merger": ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k"],
            }
    else:
        if not (audio_only or progressive):
            err = UnsupportedMediaError("No audio streams available for this link.")
            progress_tracker.update(job_id, stage="error", message=str(err), error=str(err))
            raise err
        dl_opts["format"] = "bestaudio/best"
        extract_pp: dict[str, Any] = {
            "key": "FFmpegExtractAudio",
            "preferredcodec": norm_fmt,
        }
        if norm_fmt != "wav":
            extract_pp["preferredquality"] = str(target_bitrate)
        dl_opts["postprocessors"] = [extract_pp]

    def on_progress(d: dict[str, Any]) -> None:
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            downloaded = d.get("downloaded_bytes") or 0
            pct: float | None = None
            if isinstance(total, (int, float)) and total > 0:
                pct = min(99.0, max(0.0, (float(downloaded) / float(total)) * 100.0))
            msg = f"Downloading media... {pct:.0f}%" if pct is not None else "Downloading media..."
            progress_tracker.update(job_id, stage="downloading", percent=pct, message=msg)
        elif status == "finished":
            progress_tracker.update(
                job_id,
                stage="processing",
                percent=99.0,
                message=f"Processing {norm_fmt.upper()} with FFmpeg...",
            )

    def on_postprocessor(d: dict[str, Any]) -> None:
        status = d.get("status")
        if status == "started":
            progress_tracker.update(
                job_id,
                stage="processing",
                percent=99.0,
                message=f"Finalizing {norm_fmt.upper()} container...",
            )

    dl_opts["progress_hooks"] = [on_progress]
    dl_opts["postprocessor_hooks"] = [on_postprocessor]

    try:
        with yt_dlp.YoutubeDL(dl_opts) as ydl:
            ydl.download([url])
    except Exception as exc:
        cleanup_temp_files(cleanup_glob)
        err = _classify_ytdlp_error(exc)
        progress_tracker.update(job_id, stage="error", message=str(err), error=str(err))
        raise err from exc

    expected_path = os.path.join(temp_dir, f"{file_uuid}.{norm_fmt}")
    if not os.path.isfile(expected_path):
        matches = [
            p
            for p in glob.glob(cleanup_glob)
            if os.path.isfile(p) and not p.endswith(".part")
        ]
        if matches:
            expected_path = matches[0]
            actual_ext = os.path.splitext(expected_path)[1].lstrip(".") or norm_fmt
            download_filename = f"{title_stem}.{actual_ext}"
        else:
            cleanup_temp_files(cleanup_glob)
            err = MediaExtractionError("Output media file was not produced.")
            progress_tracker.update(job_id, stage="error", message=str(err), error=str(err))
            raise err

    file_size = os.path.getsize(expected_path)
    if file_size <= 0:
        cleanup_temp_files(cleanup_glob)
        err = MediaExtractionError("Downloaded media file was empty.")
        progress_tracker.update(job_id, stage="error", message=str(err), error=str(err))
        raise err

    progress_tracker.update(
        job_id,
        stage="streaming",
        percent=100.0,
        message="Starting file download...",
    )

    return TempFilePlan(
        file_path=expected_path,
        cleanup_glob=cleanup_glob,
        filename=download_filename,
        media_type=_media_type_for_ext(norm_fmt, norm_mode),
        content_length=file_size,
    )


def cleanup_temp_files(pattern: str) -> None:
    """Remove all temporary files matching the job UUID glob pattern."""
    for path in glob.glob(pattern):
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass
