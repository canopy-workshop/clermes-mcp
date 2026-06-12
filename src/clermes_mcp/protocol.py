"""File-channel I/O against CLERMES_HOME.

No subprocess in this module. These functions read and write the protocol
files (done, disputes, announcing, halt, locks, assigned) that the dispatcher
and workers coordinate through.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from .config import Config

Kind = Literal["done", "dispute", "announce"]


_SLUG_RE = re.compile(r"[^a-z0-9-]+")
_TASK_ID_FILE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{4}-")


def now_iso() -> str:
    return datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text: str, max_len: int = 48) -> str:
    s = text.lower().strip()
    s = _SLUG_RE.sub("-", s)
    s = s.strip("-")
    if not s:
        s = "task"
    return s[:max_len]


def make_task_id(slug: str, ts: datetime | None = None) -> str:
    t = ts or datetime.now(tz=UTC)
    stamp = t.strftime("%Y-%m-%d-%H%M")
    return f"{stamp}-{slugify(slug)}"


def read_done(cfg: Config, task_id: str) -> dict | None:
    path = cfg.done_dir / f"{task_id}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return None


def read_dispute(cfg: Config, task_id: str) -> str | None:
    path = cfg.disputes_dir / f"{task_id}.md"
    if not path.is_file():
        return None
    try:
        return path.read_text()
    except OSError:
        return None


def read_announce(cfg: Config, task_id: str) -> str | None:
    path = cfg.announcing_dir / f"{task_id}.txt"
    if not path.is_file():
        return None
    try:
        return path.read_text()
    except OSError:
        return None


def write_halt(cfg: Config, task_id: str) -> Path:
    cfg.halt_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.halt_dir / task_id
    path.touch()
    return path


def list_locks(cfg: Config) -> list[dict]:
    out: list[dict] = []
    if not cfg.locks_dir.is_dir():
        return out
    for entry in sorted(cfg.locks_dir.iterdir()):
        if not entry.is_file():
            continue
        worker = entry.name.removesuffix(".lock")
        worker = worker.removeprefix("claude-")
        try:
            payload = json.loads(entry.read_text())
            out.append(
                {
                    "worker": worker,
                    "task_id": payload.get("task_id"),
                    "started_at": payload.get("started_at"),
                    "pid": payload.get("pid"),
                }
            )
        except (json.JSONDecodeError, OSError):
            out.append({"worker": worker, "task_id": None, "started_at": None, "pid": None})
    return out


def list_assigned(cfg: Config) -> dict[str, str]:
    out: dict[str, str] = {}
    if not cfg.assigned_dir.is_dir():
        return out
    for entry in sorted(cfg.assigned_dir.iterdir()):
        if not entry.is_file() or entry.name.startswith("."):
            continue
        try:
            out[entry.name] = entry.read_text().strip()
        except OSError:
            continue
    return out


def list_done(cfg: Config, limit: int = 50) -> list[str]:
    if not cfg.done_dir.is_dir():
        return []
    files = []
    for f in cfg.done_dir.iterdir():
        if f.is_file() and f.suffix == ".json":
            files.append(f)
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [f.stem for f in files[:limit]]


async def await_files(
    cfg: Config,
    task_id: str,
    kinds: tuple[Kind, ...] = ("done", "dispute"),
    timeout: float = 1800.0,
    poll: float = 2.0,
) -> tuple[Kind, dict | str]:
    """Wait for any of the given kinds to land for task_id. Raises TimeoutError on miss."""

    deadline = asyncio.get_event_loop().time() + timeout
    while True:
        if "done" in kinds:
            payload = read_done(cfg, task_id)
            if payload is not None:
                return ("done", payload)
        if "dispute" in kinds:
            text = read_dispute(cfg, task_id)
            if text is not None:
                return ("dispute", text)
        if "announce" in kinds:
            text = read_announce(cfg, task_id)
            if text is not None:
                return ("announce", text)
        if asyncio.get_event_loop().time() >= deadline:
            raise TimeoutError(
                f"no done/dispute/announce file for {task_id} after {timeout:.0f}s"
            )
        await asyncio.sleep(poll)


def worker_names_from_registry(cfg: Config) -> list[str]:
    try:
        data = json.loads(cfg.registry_file.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    workers = data.get("workers")
    if not isinstance(workers, dict):
        return []
    return list(workers.keys())


def worker_workdir_from_registry(cfg: Config, name: str) -> str | None:
    try:
        data = json.loads(cfg.registry_file.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    spec = data.get("workers", {}).get(name)
    if not isinstance(spec, dict):
        return None
    workdir = spec.get("workdir")
    return workdir if isinstance(workdir, str) else None


__all__ = [
    "now_iso",
    "slugify",
    "make_task_id",
    "read_done",
    "read_dispute",
    "read_announce",
    "write_halt",
    "list_locks",
    "list_assigned",
    "list_done",
    "await_files",
    "worker_names_from_registry",
    "worker_workdir_from_registry",
]
# Keep the linter quiet about the unused Path import — we may need it later.
_ = os
_ = Path
