"""Async job registry tests."""

from __future__ import annotations

import asyncio

from clermes_mcp.jobs import JobRegistry


async def test_submit_returns_running_status():
    reg = JobRegistry()

    async def slow():
        await asyncio.sleep(0.05)
        return 42

    job = await reg.submit("test", slow, task_id="t1")
    assert job.status == "running"
    assert job.job_id
    assert job.task_id == "t1"


async def test_submit_completes_and_stores_result():
    reg = JobRegistry()

    async def fast():
        return {"ok": True}

    job = await reg.submit("test", fast)
    await asyncio.sleep(0.05)
    fetched = reg.status(job.job_id)
    assert fetched["status"] == "done"
    assert fetched["result"] == {"ok": True}
    assert fetched["finished_at"]


async def test_submit_captures_timeout():
    reg = JobRegistry()

    async def boom():
        raise TimeoutError("nope")

    job = await reg.submit("test", boom)
    await asyncio.sleep(0.05)
    assert reg.status(job.job_id)["status"] == "timeout"


async def test_submit_captures_error():
    reg = JobRegistry()

    async def boom():
        raise ValueError("kaboom")

    job = await reg.submit("test", boom)
    await asyncio.sleep(0.05)
    rec = reg.status(job.job_id)
    assert rec["status"] == "error"
    assert "kaboom" in rec["error"]


async def test_list_reports_every_job():
    reg = JobRegistry()

    async def fast():
        return 1

    a = await reg.submit("k", fast)
    b = await reg.submit("k", fast)
    await asyncio.sleep(0.05)
    ids = {item["job_id"] for item in reg.list()}
    assert {a.job_id, b.job_id}.issubset(ids)


async def test_status_returns_none_for_unknown():
    reg = JobRegistry()
    assert reg.status("no-such-id") is None


async def test_cancel_running_job():
    reg = JobRegistry()

    async def long():
        await asyncio.sleep(5)

    job = await reg.submit("test", long)
    ok = await reg.cancel(job.job_id)
    assert ok
    assert reg.status(job.job_id)["status"] == "error"
