"""File-channel protocol tests."""

from __future__ import annotations

import asyncio
import json

import pytest

from clermes_mcp import protocol


def test_slugify_basic():
    assert protocol.slugify("Hello, World!") == "hello-world"
    assert protocol.slugify("   ") == "task"


def test_make_task_id_shape():
    tid = protocol.make_task_id("smoke")
    parts = tid.split("-")
    assert len(parts) >= 5
    assert parts[-1] == "smoke"


def test_read_done_returns_none_when_absent(cfg):
    assert protocol.read_done(cfg, "no-such-task") is None


def test_read_done_returns_parsed_json(cfg):
    payload = {"task_id": "t1", "status": "done", "result": "ok"}
    (cfg.done_dir / "t1.json").write_text(json.dumps(payload))
    out = protocol.read_done(cfg, "t1")
    assert out == payload


def test_read_dispute_returns_text(cfg):
    body = "---\ntask_id: t2\n---\nHelp"
    (cfg.disputes_dir / "t2.md").write_text(body)
    assert protocol.read_dispute(cfg, "t2") == body


def test_read_announce_returns_text(cfg):
    body = "2026-01-01T00:00:00Z claude-alpha git push grace=10s"
    (cfg.announcing_dir / "t3.txt").write_text(body)
    assert protocol.read_announce(cfg, "t3") == body


def test_write_halt_touches_file(cfg):
    path = protocol.write_halt(cfg, "t4")
    assert path.exists()
    assert path.name == "t4"


def test_list_locks_parses_payload(cfg):
    (cfg.locks_dir / "alpha.lock").write_text(
        json.dumps({"task_id": "tid", "started_at": "now", "pid": 99})
    )
    locks = protocol.list_locks(cfg)
    assert any(item["worker"] == "alpha" and item["pid"] == 99 for item in locks)


def test_list_locks_handles_claude_prefix(cfg):
    (cfg.locks_dir / "claude-gamma.lock").write_text(
        json.dumps({"task_id": "tid", "started_at": "now", "pid": 12})
    )
    locks = protocol.list_locks(cfg)
    assert any(item["worker"] == "gamma" for item in locks)


def test_list_assigned_reads_map(cfg):
    (cfg.assigned_dir / "alpha").write_text("2026-01-01-0000-foo\n")
    out = protocol.list_assigned(cfg)
    assert out["alpha"] == "2026-01-01-0000-foo"


async def test_await_files_returns_done_immediately(cfg):
    (cfg.done_dir / "t5.json").write_text(json.dumps({"task_id": "t5", "status": "done"}))
    kind, payload = await protocol.await_files(cfg, "t5", timeout=2.0, poll=0.05)
    assert kind == "done"
    assert payload["status"] == "done"


async def test_await_files_returns_dispute(cfg):
    (cfg.disputes_dir / "t6.md").write_text("question")
    kind, payload = await protocol.await_files(cfg, "t6", timeout=2.0, poll=0.05)
    assert kind == "dispute"
    assert "question" in payload


async def test_await_files_times_out(cfg):
    with pytest.raises(TimeoutError):
        await protocol.await_files(cfg, "no-such", timeout=0.3, poll=0.05)


async def test_await_files_wakes_on_late_write(cfg, tmp_path):
    async def write_later():
        await asyncio.sleep(0.1)
        (cfg.done_dir / "t7.json").write_text(json.dumps({"task_id": "t7", "status": "done"}))

    waiter = asyncio.create_task(protocol.await_files(cfg, "t7", timeout=3.0, poll=0.05))
    writer = asyncio.create_task(write_later())
    kind, payload = await waiter
    await writer
    assert kind == "done"
    assert payload["task_id"] == "t7"


def test_worker_names_from_registry(cfg):
    names = protocol.worker_names_from_registry(cfg)
    assert "alpha" in names
    assert "beta" in names


def test_worker_workdir_from_registry(cfg):
    wd = protocol.worker_workdir_from_registry(cfg, "alpha")
    assert wd is not None and wd.endswith("wa")
