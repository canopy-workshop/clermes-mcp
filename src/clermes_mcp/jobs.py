"""In-process async job registry.

The CLIENT picks blocking vs async per call. Blocking tools await
`protocol.await_files` inline. Async tools register a Job here, kick off the
wait as an asyncio.Task, return a job_id, and let the caller poll status/result.

Process-lifetime only. Restarting the server drops every running and completed
job. For durable results the caller reads done/dispute files directly through
`read_result` / `read_dispute`.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .protocol import now_iso

JobStatus = str  # "running" | "done" | "error" | "timeout"


@dataclass
class Job:
    job_id: str
    kind: str
    task_id: str | None
    status: JobStatus = "running"
    created_at: str = field(default_factory=now_iso)
    finished_at: str | None = None
    result: Any = None
    error: str | None = None
    _task: asyncio.Task | None = None

    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "task_id": self.task_id,
            "status": self.status,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "result": self.result,
            "error": self.error,
        }


class JobRegistry:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = asyncio.Lock()

    def list(self) -> list[dict]:
        return [j.to_dict() for j in self._jobs.values()]

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def status(self, job_id: str) -> dict | None:
        job = self._jobs.get(job_id)
        return job.to_dict() if job else None

    async def submit(
        self,
        kind: str,
        coro_factory: Callable[[], Awaitable[Any]],
        *,
        task_id: str | None = None,
    ) -> Job:
        job_id = uuid.uuid4().hex
        job = Job(job_id=job_id, kind=kind, task_id=task_id)
        self._jobs[job_id] = job

        async def runner() -> None:
            try:
                result = await coro_factory()
                job.status = "done"
                job.result = result
            except TimeoutError as exc:
                job.status = "timeout"
                job.error = str(exc) or "timeout"
            # Surface every failure to the client; the dispatcher tool will repackage it.
            except Exception as exc:  # noqa: BLE001
                job.status = "error"
                job.error = f"{type(exc).__name__}: {exc}"
            finally:
                job.finished_at = now_iso()

        job._task = asyncio.create_task(runner())
        return job

    async def cancel(self, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if not job or job._task is None:
            return False
        if job.status != "running":
            return False
        job._task.cancel()
        try:
            await job._task
        except asyncio.CancelledError:
            pass
        job.status = "error"
        job.error = "cancelled"
        job.finished_at = now_iso()
        return True


__all__ = ["Job", "JobRegistry"]
