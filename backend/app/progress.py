"""Thread-safe in-memory progress store for SSE download status updates."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class JobProgress:
    """Current status snapshot for a download job."""

    stage: str = "queued"  # queued | extracting | downloading | processing | streaming | done | error
    percent: float | None = None
    message: str = "Initializing..."
    error: str | None = None
    updated_at: float = field(default_factory=time.monotonic)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "percent": self.percent,
            "message": self.message,
            "error": self.error,
        }


class ProgressTracker:
    """Tracks active download jobs and pushes updates to async SSE listeners."""

    def __init__(self, ttl_seconds: int = 900) -> None:
        self._jobs: dict[str, JobProgress] = {}
        self._events: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ttl_seconds = ttl_seconds

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def _prune_stale(self) -> None:
        now = time.monotonic()
        stale = [
            job_id
            for job_id, state in self._jobs.items()
            if now - state.updated_at > self._ttl_seconds and not self._events.get(job_id)
        ]
        for job_id in stale:
            self._jobs.pop(job_id, None)

    def update(
        self,
        job_id: str | None,
        *,
        stage: str,
        message: str,
        percent: float | None = None,
        error: str | None = None,
    ) -> None:
        if not job_id:
            return
        self._prune_stale()
        state = JobProgress(
            stage=stage,
            percent=percent,
            message=message,
            error=error,
            updated_at=time.monotonic(),
        )
        self._jobs[job_id] = state
        payload = state.to_dict()

        queues = self._events.get(job_id)
        if not queues:
            return

        if self._loop and self._loop.is_running():
            for q in list(queues):
                self._loop.call_soon_threadsafe(q.put_nowait, payload)
        else:
            for q in list(queues):
                q.put_nowait(payload)

    def subscribe(self, job_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._events.setdefault(job_id, []).append(queue)
        if job_id in self._jobs:
            queue.put_nowait(self._jobs[job_id].to_dict())
        return queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        queues = self._events.get(job_id)
        if not queues:
            return
        try:
            queues.remove(queue)
        except ValueError:
            pass
        if not queues:
            self._events.pop(job_id, None)


progress_tracker = ProgressTracker()
