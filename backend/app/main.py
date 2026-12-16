"""FastAPI entrypoint for the Universal Media Downloader."""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Literal
from urllib.parse import quote

import httpx
from fastapi import BackgroundTasks, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .media import (
    DirectStreamPlan,
    MediaExtractionError,
    RestrictedMediaError,
    TempFilePlan,
    UnsupportedMediaError,
    cleanup_temp_files,
    extract_media_info,
    prepare_download,
)
from .progress import progress_tracker
from .ratelimit import download_rate_limiter, extract_client_ip, info_rate_limiter
from .security import URLValidationError, validate_public_url

@asynccontextmanager
async def lifespan(_app: FastAPI):
    progress_tracker.bind_loop(asyncio.get_running_loop())
    yield


app = FastAPI(
    title="Universal Media Downloader API",
    version="1.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

# Allow Vite dev server in local development
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


class InfoRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)


def _content_disposition_header(filename: str) -> str:
    ascii_fallback = filename.encode("ascii", "ignore").decode("ascii").strip()
    if not ascii_fallback or ascii_fallback.startswith("."):
        ext = os.path.splitext(filename)[1] or ""
        ascii_fallback = f"media{ext}"
    ascii_fallback = ascii_fallback.replace('"', "")
    utf8_encoded = quote(filename, safe="")
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_encoded}"


@app.get("/api/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/info")
async def get_media_info(payload: InfoRequest, request: Request) -> JSONResponse:
    allowed, retry_after = info_rate_limiter.check(extract_client_ip(request))
    if not allowed:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={
                "detail": "Too many requests. Please wait a moment and try again.",
                "code": "rate_limited",
            },
        )
    try:
        data = await asyncio.to_thread(extract_media_info, payload.url)
        return JSONResponse(status_code=200, content=data)
    except URLValidationError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc), "code": "invalid_url"})
    except RestrictedMediaError as exc:
        return JSONResponse(status_code=403, content={"detail": str(exc), "code": "restricted_media"})
    except UnsupportedMediaError as exc:
        return JSONResponse(status_code=422, content={"detail": str(exc), "code": "unsupported_media"})
    except MediaExtractionError as exc:
        return JSONResponse(status_code=502, content={"detail": str(exc), "code": "extraction_failed"})
    except Exception:
        return JSONResponse(
            status_code=500,
            content={"detail": "An unexpected error occurred while inspecting this link.", "code": "server_error"},
        )


@app.get("/api/progress/{job_id}")
async def stream_progress(job_id: str, request: Request) -> StreamingResponse:
    """Server-Sent Events endpoint for real-time download/processing progress."""
    queue = progress_tracker.subscribe(job_id)

    async def event_generator() -> AsyncIterator[str]:
        try:
            yield f"data: {json.dumps({'stage': 'connected', 'percent': None, 'message': 'Connected'})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(item)}\n\n"
                    if item.get("stage") in {"done", "error"}:
                        break
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            progress_tracker.unsubscribe(job_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def _open_safe_direct_stream(
    plan: DirectStreamPlan,
) -> tuple[httpx.AsyncClient, httpx.Response]:
    """Open upstream HTTP stream while validating any redirect targets against SSRF."""

    async def check_redirect(response: httpx.Response) -> None:
        if response.is_redirect:
            location = response.headers.get("location")
            if location:
                next_url = str(response.url.join(location))
                validate_public_url(next_url)

    client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=15.0, read=60.0, write=15.0, pool=15.0),
        follow_redirects=True,
        event_hooks={"response": [check_redirect]},
    )
    try:
        req = client.build_request("GET", plan.url, headers=plan.headers)
        resp = await client.send(req, stream=True)
        if resp.status_code >= 400:
            await resp.aclose()
            await client.aclose()
            raise MediaExtractionError(f"Upstream stream returned HTTP {resp.status_code}")
        return client, resp
    except Exception:
        await client.aclose()
        raise


@app.get("/api/download")
async def download_media(
    request: Request,
    background_tasks: BackgroundTasks,
    url: str = Query(..., min_length=1, max_length=2048),
    mode: Literal["video", "audio"] = Query("video"),
    format: str = Query("mp4"),
    quality: str = Query("720p"),
    job_id: str | None = Query(None, max_length=64),
):
    allowed, retry_after = download_rate_limiter.check(extract_client_ip(request))
    if not allowed:
        msg = "Too many download requests. Please wait a moment and try again."
        progress_tracker.update(job_id, stage="error", message=msg, error=msg)
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={"detail": msg, "code": "rate_limited"},
        )
    try:
        plan = await asyncio.to_thread(prepare_download, url, mode, format, quality, job_id)
    except URLValidationError as exc:
        progress_tracker.update(job_id, stage="error", message=str(exc), error=str(exc))
        return JSONResponse(status_code=400, content={"detail": str(exc), "code": "invalid_url"})
    except RestrictedMediaError as exc:
        progress_tracker.update(job_id, stage="error", message=str(exc), error=str(exc))
        return JSONResponse(status_code=403, content={"detail": str(exc), "code": "restricted_media"})
    except UnsupportedMediaError as exc:
        progress_tracker.update(job_id, stage="error", message=str(exc), error=str(exc))
        return JSONResponse(status_code=422, content={"detail": str(exc), "code": "unsupported_media"})
    except MediaExtractionError as exc:
        progress_tracker.update(job_id, stage="error", message=str(exc), error=str(exc))
        return JSONResponse(status_code=502, content={"detail": str(exc), "code": "extraction_failed"})
    except Exception:
        msg = "Failed to prepare media download. Please try another format or link."
        progress_tracker.update(job_id, stage="error", message=msg, error=msg)
        return JSONResponse(status_code=500, content={"detail": msg, "code": "server_error"})

    if isinstance(plan, DirectStreamPlan):
        try:
            client, upstream_resp = await _open_safe_direct_stream(plan)
            headers = {
                "Content-Disposition": _content_disposition_header(plan.filename),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            }
            upstream_len = upstream_resp.headers.get("content-length") or (
                str(plan.content_length) if plan.content_length else None
            )
            if upstream_len:
                headers["Content-Length"] = upstream_len

            async def direct_byte_stream() -> AsyncIterator[bytes]:
                total_len = int(upstream_len) if upstream_len and upstream_len.isdigit() else None
                sent = 0
                try:
                    async for chunk in upstream_resp.aiter_bytes(chunk_size=65536):
                        sent += len(chunk)
                        if total_len and job_id:
                            pct = min(99.0, (sent / total_len) * 100.0)
                            progress_tracker.update(
                                job_id,
                                stage="streaming",
                                percent=pct,
                                message=f"Streaming to device... {pct:.0f}%",
                            )
                        yield chunk
                    progress_tracker.update(
                        job_id,
                        stage="done",
                        percent=100.0,
                        message="Download complete!",
                    )
                finally:
                    await upstream_resp.aclose()
                    await client.aclose()

            return StreamingResponse(
                direct_byte_stream(),
                media_type=plan.media_type,
                headers=headers,
            )
        except Exception:
            # Transparent fallback if direct URL rejects streaming
            pass

    if not isinstance(plan, TempFilePlan):
        # Fallback retry via yt-dlp temp file if direct streaming failed above
        try:
            # Force temp file path by requesting yt-dlp download when direct stream failed
            plan = await asyncio.to_thread(
                prepare_download, url, mode, format, quality, job_id, True
            )
        except Exception as exc:
            msg = str(exc) or "Download failed."
            progress_tracker.update(job_id, stage="error", message=msg, error=msg)
            return JSONResponse(status_code=502, content={"detail": msg, "code": "extraction_failed"})

    assert isinstance(plan, TempFilePlan)
    headers = {
        "Content-Disposition": _content_disposition_header(plan.filename),
        "Content-Length": str(plan.content_length),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }

    async def file_byte_stream() -> AsyncIterator[bytes]:
        sent = 0
        try:
            with open(plan.file_path, "rb") as f:
                while True:
                    chunk = await asyncio.to_thread(f.read, 65536)
                    if not chunk:
                        break
                    sent += len(chunk)
                    if plan.content_length > 0 and job_id:
                        pct = min(100.0, (sent / plan.content_length) * 100.0)
                        progress_tracker.update(
                            job_id,
                            stage="streaming",
                            percent=pct,
                            message="Sending file to device...",
                        )
                    yield chunk
            progress_tracker.update(
                job_id,
                stage="done",
                percent=100.0,
                message="Download ready!",
            )
        finally:
            # Always clean up even if streaming is aborted prematurely
            cleanup_temp_files(plan.cleanup_glob)

    background_tasks.add_task(cleanup_temp_files, plan.cleanup_glob)
    return StreamingResponse(
        file_byte_stream(),
        media_type=plan.media_type,
        headers=headers,
        background=background_tasks,
    )


# Serve built React static assets in production
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if STATIC_DIR.is_dir():
    assets_dir = STATIC_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "API endpoint not found."})
        candidate = (STATIC_DIR / full_path).resolve()
        if full_path and candidate.is_file() and str(candidate).startswith(str(STATIC_DIR.resolve())):
            return FileResponse(str(candidate))
        index_file = STATIC_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file))
        return JSONResponse(status_code=404, content={"detail": "Frontend build not found."})
