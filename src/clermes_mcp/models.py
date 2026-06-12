"""Pydantic schemas for tool args + return shapes."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Mode = Literal["blocking", "async"]
WorkerState = Literal["claude", "bash", "dead", "other"]
JobStatus = Literal["running", "done", "error", "timeout"]
ResultStatus = Literal["done", "blocked", "disputed", "error"]


class Worker(BaseModel):
    name: str
    state: str
    alive: bool
    locked: bool
    task_id: str | None = None
    workdir: str | None = None


class PaneClassification(BaseModel):
    state: str
    flags: list[str] = Field(default_factory=list)
    hint: str | None = None


class WorkerSnapshot(BaseModel):
    state: str
    recent: str
    lock: str
    classification: PaneClassification | None = None


class FleetSnapshot(BaseModel):
    timestamp: str
    workers: dict[str, WorkerSnapshot]


class CaptureResult(BaseModel):
    worker: str
    pane_text: str
    classification: PaneClassification


class OpenTask(BaseModel):
    worker: str
    task_id: str
    started_at: str | None = None
    pid: int | None = None
    assigned: bool = False


class DoneRecord(BaseModel):
    task_id: str
    worker: str | None = None
    status: ResultStatus | str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    result: Any = None
    artifacts: list[str] = Field(default_factory=list)
    commits: list[str] = Field(default_factory=list)
    session_id: str | None = None
    next_action: Any = None
    extra: dict[str, Any] = Field(default_factory=dict)


class DispatchArgs(BaseModel):
    worker: str
    brief: str
    slug: str | None = None
    wait: bool = True
    mode: Mode = "blocking"
    timeout: float = 1800.0
    public_artifact: bool = False
    auto_heal: bool = True
    anti_compact_resend: bool = True


class DispatchResult(BaseModel):
    task_id: str
    worker: str
    healed: bool = False
    resent: bool = False
    mode: Mode
    status: str | None = None
    result: DoneRecord | dict | None = None
    job_id: str | None = None
    notice: str | None = None


class ReplyArgs(BaseModel):
    worker: str
    message: str
    mode: Mode = "blocking"
    timeout: float = 1800.0
    task_id: str | None = None
    wait_for_task_id: str | None = None


class JobRecord(BaseModel):
    job_id: str
    status: JobStatus
    kind: str
    task_id: str | None = None
    created_at: str
    finished_at: str | None = None
    result: Any = None
    error: str | None = None


class DispatcherCall(BaseModel):
    ok: bool
    returncode: int
    stdout: str
    stderr: str
    hint: str | None = None
