"""Dispatcher wrapper tests against the stub."""

from __future__ import annotations

import json

import pytest

from clermes_mcp.dispatcher import Dispatcher, DispatcherError


async def test_snapshot_returns_json(cfg):
    d = Dispatcher(cfg)
    data = await d.snapshot_json()
    assert "workers" in data
    assert "alpha" in data["workers"]
    assert data["workers"]["alpha"]["state"] == "dead"


async def test_list_returns_text_table(cfg):
    call = await Dispatcher(cfg).list()
    assert call.ok
    assert "WORKER" in call.stdout
    assert "alpha" in call.stdout


async def test_send_and_capture_roundtrip(cfg):
    d = Dispatcher(cfg)
    spawn = await d.spawn("alpha")
    assert spawn.ok

    send = await d.send("alpha", "hello-from-test TASK_ID: 2026-01-01-0000-smoke")
    assert send.ok

    cap = await d.capture("alpha", lines=40)
    assert cap.ok
    assert "hello-from-test" in cap.stdout


async def test_kill_marks_dead(cfg):
    d = Dispatcher(cfg)
    await d.spawn("alpha")
    await d.kill("alpha")
    data = await d.snapshot_json()
    assert data["workers"]["alpha"]["state"] == "dead"


async def test_dispatcher_error_when_bin_missing(monkeypatch, cfg):
    cfg.bin = None
    d = Dispatcher(cfg)
    with pytest.raises(DispatcherError):
        await d.list()


async def test_pipefail_hint_on_unknown_subcommand(cfg):
    d = Dispatcher(cfg)
    call = await d._run("not-a-real-subcommand")
    assert not call.ok
    assert call.returncode != 0
    assert call.hint is not None


async def test_health_returns_state_word(cfg):
    d = Dispatcher(cfg)
    await d.spawn("alpha")
    call = await d.health("alpha")
    assert call.ok
    assert call.stdout.strip() == "claude"


async def test_argv_safety_with_shell_metacharacters(cfg):
    # The brief contains backticks and a redirect that would explode under
    # shell=True. Pass through send as a literal argv element.
    d = Dispatcher(cfg)
    await d.spawn("alpha")
    nasty = "`rm -rf /tmp/should-not-touch` > /tmp/escape $(echo no) TASK_ID: 2026-01-01-0000-x"
    call = await d.send("alpha", nasty)
    assert call.ok
    cap = await d.capture("alpha", lines=20)
    assert "rm -rf" in cap.stdout  # literal text was paste-buffered, not executed


async def test_snapshot_picks_up_lock(cfg):
    (cfg.locks_dir / "alpha.lock").write_text(
        json.dumps({"task_id": "tid", "started_at": "now", "pid": 1})
    )
    data = await Dispatcher(cfg).snapshot_json()
    assert data["workers"]["alpha"]["lock"]
