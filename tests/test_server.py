"""In-process tool-call tests against the FastMCP server."""

from __future__ import annotations

import json

import pytest

from clermes_mcp.server import build_server, build_tool_schemas


def _tool_names(mcp):
    import asyncio as _a

    async def go():
        tools = await mcp.list_tools()
        return [t.name for t in tools]

    return _a.get_event_loop().run_until_complete(go()) if False else _a.run(go())


async def test_read_tools_registered(cfg):
    mcp = build_server(cfg)
    tools = await mcp.list_tools()
    names = {t.name for t in tools}
    for n in (
        "list_workers",
        "fleet_snapshot",
        "capture",
        "worker_health",
        "list_open_tasks",
        "read_dispute",
        "read_result",
        "list_done",
        "list_jobs",
        "job_status",
        "job_result",
    ):
        assert n in names


async def test_operator_role_has_action_tools(cfg):
    cfg.role = "operator"
    mcp = build_server(cfg)
    tools = await mcp.list_tools()
    names = {t.name for t in tools}
    for n in ("dispatch", "respawn", "kill", "spawn", "heal_fleet", "reply", "halt"):
        assert n in names


async def test_worker_role_omits_action_tools(cfg):
    cfg.role = "worker"
    mcp = build_server(cfg)
    tools = await mcp.list_tools()
    names = {t.name for t in tools}
    for n in ("dispatch", "respawn", "kill", "spawn", "heal_fleet", "reply", "halt"):
        assert n not in names
    # Read tools still present.
    assert "list_workers" in names
    assert "fleet_snapshot" in names


async def test_worker_role_dispatch_call_is_unknown(cfg):
    from mcp.server.fastmcp.exceptions import ToolError

    cfg.role = "worker"
    mcp = build_server(cfg)
    with pytest.raises(ToolError):
        await mcp.call_tool("dispatch", {"worker": "alpha", "brief": "hi"})


async def test_list_workers_returns_fleet(cfg):
    mcp = build_server(cfg)
    result = await mcp.call_tool("list_workers", {})
    payload = _extract_payload(result)
    assert isinstance(payload, list)
    names = {item.get("name") for item in payload if isinstance(item, dict)}
    assert {"alpha", "beta"}.issubset(names)


async def test_fleet_snapshot_has_classification(cfg):
    mcp = build_server(cfg)
    result = await mcp.call_tool("fleet_snapshot", {})
    payload = _extract_payload(result)
    workers = payload.get("workers", {})
    assert "alpha" in workers
    assert "classification" in workers["alpha"]


async def test_capture_returns_pane_text(cfg):
    mcp = build_server(cfg)
    await mcp.call_tool("spawn", {"worker": "alpha"})
    # The stub records sends to its pane file; do one.
    from clermes_mcp.dispatcher import Dispatcher
    await Dispatcher(cfg).send("alpha", "sentinel-text TASK_ID: 2026-01-01-0000-x")
    result = await mcp.call_tool("capture", {"worker": "alpha", "lines": 40})
    payload = _extract_payload(result)
    assert "sentinel-text" in payload["pane_text"]
    assert payload["classification"]["state"]


async def test_read_dispute_returns_text(cfg):
    body = "---\ntask_id: t-x\n---\nHelp"
    (cfg.disputes_dir / "t-x.md").write_text(body)
    mcp = build_server(cfg)
    result = await mcp.call_tool("read_dispute", {"task_id": "t-x"})
    payload = _extract_payload(result)
    assert payload["text"] == body


async def test_read_result_parses_done(cfg):
    payload = {"task_id": "t-y", "status": "done", "result": "ok"}
    (cfg.done_dir / "t-y.json").write_text(json.dumps(payload))
    mcp = build_server(cfg)
    result = await mcp.call_tool("read_result", {"task_id": "t-y"})
    out = _extract_payload(result)
    assert out["result"]["status"] == "done"


async def test_list_open_tasks_includes_locks(cfg):
    (cfg.locks_dir / "alpha.lock").write_text(
        json.dumps({"task_id": "tid", "started_at": "now", "pid": 1})
    )
    mcp = build_server(cfg)
    result = await mcp.call_tool("list_open_tasks", {})
    payload = _extract_payload(result)
    assert any(item["worker"] == "alpha" and item["task_id"] == "tid" for item in payload)


async def test_halt_writes_file(cfg):
    cfg.role = "operator"
    mcp = build_server(cfg)
    result = await mcp.call_tool("halt", {"task_id": "tid-halt"})
    payload = _extract_payload(result)
    assert (cfg.halt_dir / "tid-halt").exists()
    assert payload["halt_file"].endswith("tid-halt")


def test_build_tool_schemas_has_dispatch(cfg):
    cfg.role = "operator"
    schemas = build_tool_schemas(cfg)
    names = {s["name"] for s in schemas}
    assert "dispatch" in names


def _extract_payload(result):
    # FastMCP call_tool returns either:
    #   (Sequence[ContentBlock], structured_dict)
    #   dict[str, Any] — sometimes wrapping a list as {"result": [...]}
    #   Sequence[ContentBlock]
    if isinstance(result, tuple) and len(result) == 2:
        blocks, structured = result
        if structured is not None:
            return _unwrap_result(structured)
        return _decode_blocks(blocks)
    if isinstance(result, dict):
        return _unwrap_result(result)
    return _decode_blocks(result)


def _unwrap_result(value):
    if isinstance(value, dict) and set(value.keys()) == {"result"}:
        return value["result"]
    return value


def _decode_blocks(blocks):
    # ContentBlock objects have .text; concatenate and try json.loads.
    if not blocks:
        return None
    texts = []
    for b in blocks:
        text = getattr(b, "text", None)
        if text:
            texts.append(text)
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except Exception:
        return joined
