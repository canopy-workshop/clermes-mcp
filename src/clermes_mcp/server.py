"""FastMCP server: tool surface, role gating, transports.

The role rule is enforced by simply not registering ACTION tools when the
server runs as `worker`. A worker-role client therefore sees no dispatch,
respawn, kill, reply, halt, spawn, or heal_fleet in its tool list. That is
the strongest possible gate: no surface to call.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import protocol
from .config import Config, load_config
from .dispatcher import Dispatcher, DispatcherError
from .jobs import JobRegistry
from .models import Mode
from .pane import classify_pane

logger = logging.getLogger("clermes_mcp.server")

ANTI_COMPACT_WAIT_SECONDS = 30.0
PROTOCOL_FOOTER_TEMPLATE = """
---
TASK_ID: {task_id}
On start: acquire {locks_dir}/{worker_lock}.lock with task_id, started_at, pid.
On completion: write {done_dir}/{task_id}.json with status (done|blocked|disputed|error), result, artifacts, then release the lock.
If you need a decision: write {disputes_dir}/{task_id}.md and stop.
Before any irreversible external action (push, deploy, external POST): write {announcing_dir}/{task_id}.txt, sleep the grace window, check {halt_dir}/{task_id}, then proceed.
""".strip()


def _redact(text: str) -> str:
    text = re.sub(r"(?i)bearer\s+[A-Za-z0-9._\-]+", "Bearer ***", text)
    text = re.sub(r"\bsk-[A-Za-z0-9_\-]{12,}\b", "sk-***", text)
    text = re.sub(r"\bghp_[A-Za-z0-9]{20,}\b", "ghp_***", text)
    text = re.sub(r"(?i)(token=)[^&\s\"]+", r"\1***", text)
    return text


def _classification_dict(text: str) -> dict[str, Any]:
    c = classify_pane(text)
    return {"state": c.state, "flags": c.flags, "hint": c.hint}


def _synthesize_workers(snapshot: dict, cfg: Config) -> list[dict]:
    workers = []
    for name, info in (snapshot.get("workers") or {}).items():
        state = info.get("state", "dead")
        alive = state != "dead"
        lock_raw = info.get("lock") or ""
        locked = bool(lock_raw)
        task_id: str | None = None
        if locked:
            try:
                import json as _json

                payload = _json.loads(lock_raw)
                if isinstance(payload, dict):
                    task_id = payload.get("task_id")
            except Exception:  # noqa: BLE001
                pass
        workers.append(
            {
                "name": name,
                "state": state,
                "alive": alive,
                "locked": locked,
                "task_id": task_id,
                "workdir": protocol.worker_workdir_from_registry(cfg, name),
            }
        )
    return workers


def _build_brief(cfg: Config, worker: str, task_id: str, brief: str, public_artifact: bool) -> str:
    parts: list[str] = []
    if public_artifact:
        parts.append(cfg.voice_preamble)
        parts.append("")
    parts.append(brief.rstrip())
    parts.append("")
    parts.append(
        PROTOCOL_FOOTER_TEMPLATE.format(
            task_id=task_id,
            worker_lock=worker,
            locks_dir=str(cfg.locks_dir),
            done_dir=str(cfg.done_dir),
            disputes_dir=str(cfg.disputes_dir),
            announcing_dir=str(cfg.announcing_dir),
            halt_dir=str(cfg.halt_dir),
        )
    )
    return "\n".join(parts)


def build_server(cfg: Config | None = None) -> FastMCP:
    cfg = cfg or load_config()
    mcp = FastMCP("clermes", instructions=_server_instructions(cfg))
    dispatcher = Dispatcher(cfg)
    jobs = JobRegistry()

    _register_read_tools(mcp, cfg, dispatcher, jobs)
    if cfg.role == "operator":
        _register_action_tools(mcp, cfg, dispatcher, jobs)
    else:
        logger.info("clermes-mcp running as worker role; action tools not registered")

    return mcp


def _server_instructions(cfg: Config) -> str:
    return (
        "Clermes fleet tools. Role: "
        f"{cfg.role}. "
        "Read tools: list_workers, fleet_snapshot, capture, worker_health, list_open_tasks, "
        "read_dispute, read_result, list_done, list_jobs, job_status, job_result. "
        "Action tools (operator only): dispatch, respawn, kill, spawn, heal_fleet, reply, halt. "
        "Outbound to humans is never exposed by this server."
    )


def _register_read_tools(
    mcp: FastMCP, cfg: Config, dispatcher: Dispatcher, jobs: JobRegistry
) -> None:
    @mcp.tool(description="List every worker with state, alive, locked flag, and current task.")
    async def list_workers() -> list[dict]:
        try:
            snap = await dispatcher.snapshot_json()
        except DispatcherError as e:
            return [{"error": _redact(str(e))}]
        return _synthesize_workers(snap, cfg)

    @mcp.tool(description="Full fleet snapshot with pane text and classification per worker.")
    async def fleet_snapshot() -> dict:
        try:
            snap = await dispatcher.snapshot_json()
        except DispatcherError as e:
            return {"error": _redact(str(e))}
        for name, info in (snap.get("workers") or {}).items():
            info["classification"] = _classification_dict(info.get("recent", ""))
            del name  # silence linter
        return snap

    @mcp.tool(description="Capture the last N lines of a worker's pane and classify it.")
    async def capture(worker: str, lines: int = 80) -> dict:
        try:
            call = await dispatcher.capture(worker, lines=lines)
        except DispatcherError as e:
            return {"error": _redact(str(e))}
        if not call.ok:
            return {"error": _redact(call.stderr or call.hint or "capture failed")}
        return {
            "worker": worker,
            "pane_text": call.stdout,
            "classification": _classification_dict(call.stdout),
        }

    @mcp.tool(description="Health of a worker pane: claude | bash | dead | other:<proc>.")
    async def worker_health(worker: str) -> dict:
        try:
            call = await dispatcher.health(worker)
        except DispatcherError as e:
            return {"error": _redact(str(e))}
        return {"worker": worker, "state": call.stdout.strip(), "ok": call.ok}

    @mcp.tool(description="In-flight tasks across the fleet (lock files joined with assigned).")
    async def list_open_tasks() -> list[dict]:
        locks = protocol.list_locks(cfg)
        assigned = protocol.list_assigned(cfg)
        seen = set()
        out: list[dict] = []
        for entry in locks:
            w = entry["worker"]
            seen.add(w)
            entry_out = dict(entry)
            entry_out["assigned"] = assigned.get(w) is not None
            out.append(entry_out)
        for w, tid in assigned.items():
            if w in seen:
                continue
            out.append({"worker": w, "task_id": tid, "assigned": True})
        return out

    @mcp.tool(description="Read a dispute file by task_id; returns raw markdown or null.")
    async def read_dispute(task_id: str) -> dict:
        text = protocol.read_dispute(cfg, task_id)
        return {"task_id": task_id, "text": text}

    @mcp.tool(description="Read a done file by task_id; returns parsed JSON or null.")
    async def read_result(task_id: str) -> dict:
        payload = protocol.read_done(cfg, task_id)
        return {"task_id": task_id, "result": payload}

    @mcp.tool(description="List the most recent completed task ids (most-recent first).")
    async def list_done(limit: int = 50) -> list[str]:
        return protocol.list_done(cfg, limit=limit)

    @mcp.tool(description="List every async job tracked by this server process.")
    async def list_jobs() -> list[dict]:
        return jobs.list()

    @mcp.tool(description="Status of one async job.")
    async def job_status(job_id: str) -> dict:
        rec = jobs.status(job_id)
        return rec or {"error": "job not found"}

    @mcp.tool(description="Result of a finished async job (or current status if still running).")
    async def job_result(job_id: str) -> dict:
        rec = jobs.status(job_id)
        return rec or {"error": "job not found"}


def _register_action_tools(
    mcp: FastMCP, cfg: Config, dispatcher: Dispatcher, jobs: JobRegistry
) -> None:
    @mcp.tool(
        description=(
            "Dispatch a task to a worker. Generates the task_id, prepends the optional "
            "voice preamble, appends the PROTOCOL footer. Auto-heals the worker pane "
            "(kill+spawn) if it is not in 'claude' state. After ~30s, re-checks for the "
            "compact-then-idle swallow signature and resends once. Returns the done file "
            "payload when wait=true, blocking, or a job_id when mode=async."
        )
    )
    async def dispatch(
        worker: str,
        brief: str,
        slug: str | None = None,
        wait: bool = True,
        mode: Mode = "blocking",
        timeout: float = 1800.0,
        public_artifact: bool = False,
        auto_heal: bool = True,
        anti_compact_resend: bool = True,
    ) -> dict:
        task_id = protocol.make_task_id(slug or brief.splitlines()[0] if brief else "task")
        full_brief = _build_brief(cfg, worker, task_id, brief, public_artifact)

        healed = False
        if auto_heal:
            try:
                snap = await dispatcher.snapshot_json()
                entry = (snap.get("workers") or {}).get(worker, {})
                state = entry.get("state", "dead")
                if state != "claude":
                    await dispatcher.kill(worker)
                    await dispatcher.spawn(worker)
                    healed = True
            except DispatcherError as e:
                return {
                    "task_id": task_id,
                    "worker": worker,
                    "error": _redact(str(e)),
                }

        send = await dispatcher.send(worker, full_brief)
        if not send.ok:
            return {
                "task_id": task_id,
                "worker": worker,
                "healed": healed,
                "error": _redact(send.stderr or send.hint or "send failed"),
            }

        resent = False
        if anti_compact_resend:

            async def watch_for_swallow() -> bool:
                await asyncio.sleep(ANTI_COMPACT_WAIT_SECONDS)
                cap = await dispatcher.capture(worker, lines=80)
                if not cap.ok:
                    return False
                cls = classify_pane(cap.stdout)
                if "compact_then_idle" in cls.flags:
                    again = await dispatcher.send(worker, full_brief)
                    return again.ok
                return False

            if not wait:
                # Detached: schedule the watcher but do not block.
                asyncio.create_task(watch_for_swallow())
            else:
                resent = await watch_for_swallow()

        if not wait:
            return {
                "task_id": task_id,
                "worker": worker,
                "healed": healed,
                "resent": resent,
                "mode": mode,
                "status": "dispatched",
            }

        if mode == "async":
            async def waiter() -> dict:
                kind, payload = await protocol.await_files(
                    cfg, task_id, timeout=timeout, poll=2.0
                )
                return {"kind": kind, "payload": payload}

            job = await jobs.submit("dispatch", waiter, task_id=task_id)
            return {
                "task_id": task_id,
                "worker": worker,
                "healed": healed,
                "resent": resent,
                "mode": "async",
                "job_id": job.job_id,
                "status": "running",
            }

        try:
            kind, payload = await protocol.await_files(cfg, task_id, timeout=timeout, poll=2.0)
        except TimeoutError as e:
            return {
                "task_id": task_id,
                "worker": worker,
                "healed": healed,
                "resent": resent,
                "mode": mode,
                "status": "timeout",
                "error": str(e),
            }
        return {
            "task_id": task_id,
            "worker": worker,
            "healed": healed,
            "resent": resent,
            "mode": mode,
            "status": kind,
            "result": payload,
        }

    @mcp.tool(description="Respawn one worker: kill, then spawn. Returns the state after.")
    async def respawn(worker: str) -> dict:
        try:
            await dispatcher.kill(worker)
            spawn_call = await dispatcher.spawn(worker)
            snap = await dispatcher.snapshot_json()
        except DispatcherError as e:
            return {"worker": worker, "error": _redact(str(e))}
        state = (snap.get("workers") or {}).get(worker, {}).get("state", "unknown")
        return {"worker": worker, "state_after": state, "ok": spawn_call.ok}

    @mcp.tool(description="Spawn a worker if not already alive.")
    async def spawn(worker: str) -> dict:
        try:
            call = await dispatcher.spawn(worker)
        except DispatcherError as e:
            return {"worker": worker, "error": _redact(str(e))}
        return {"worker": worker, "ok": call.ok, "stdout": call.stdout}

    @mcp.tool(description="Kill a worker's tmux session. Session file is preserved for resume.")
    async def kill(worker: str) -> dict:
        try:
            call = await dispatcher.kill(worker)
        except DispatcherError as e:
            return {"worker": worker, "error": _redact(str(e))}
        return {"worker": worker, "ok": call.ok, "stdout": call.stdout}

    @mcp.tool(description="Heal the whole fleet: respawn dead workers, resume Claude in bash panes.")
    async def heal_fleet() -> dict:
        try:
            call = await dispatcher.heal()
        except DispatcherError as e:
            return {"error": _redact(str(e))}
        return {"ok": call.ok, "stdout": call.stdout}

    @mcp.tool(
        description=(
            "Reply to a worker without adding a new TASK_ID footer. Use to answer a "
            "dispute or select an injection-dialog option. If wait_for_task_id is "
            "given, the call blocks until that task's done/dispute file appears."
        )
    )
    async def reply(
        worker: str,
        message: str,
        wait_for_task_id: str | None = None,
        mode: Mode = "blocking",
        timeout: float = 1800.0,
    ) -> dict:
        try:
            call = await dispatcher.send(worker, message)
        except DispatcherError as e:
            return {"worker": worker, "error": _redact(str(e))}
        if not call.ok:
            return {
                "worker": worker,
                "error": _redact(call.stderr or call.hint or "send failed"),
            }
        if not wait_for_task_id:
            return {"worker": worker, "ok": True}
        if mode == "async":
            async def waiter() -> dict:
                kind, payload = await protocol.await_files(
                    cfg, wait_for_task_id, timeout=timeout
                )
                return {"kind": kind, "payload": payload}

            job = await jobs.submit("reply", waiter, task_id=wait_for_task_id)
            return {"worker": worker, "ok": True, "mode": "async", "job_id": job.job_id}
        try:
            kind, payload = await protocol.await_files(
                cfg, wait_for_task_id, timeout=timeout
            )
        except TimeoutError as e:
            return {
                "worker": worker,
                "status": "timeout",
                "error": str(e),
            }
        return {"worker": worker, "status": kind, "result": payload}

    @mcp.tool(
        description=(
            "Halt an announced action by touching the halt file for the given task_id. "
            "Useful when an announce/grace-window action should not proceed."
        )
    )
    async def halt(task_id: str) -> dict:
        path = protocol.write_halt(cfg, task_id)
        return {"task_id": task_id, "halt_file": str(path)}


def build_tool_schemas(cfg: Config | None = None) -> list[dict]:
    cfg = cfg or load_config()
    mcp = build_server(cfg)

    async def _collect() -> list[dict]:
        tools = await mcp.list_tools()
        return [
            {
                "name": t.name,
                "description": t.description,
                "inputSchema": t.inputSchema,
            }
            for t in tools
        ]

    return asyncio.run(_collect())


def serve(cfg: Config, transport: str = "http") -> int:
    mcp = build_server(cfg)
    if transport == "stdio":
        asyncio.run(mcp.run_stdio_async())
        return 0
    if cfg.token is None:
        logger.warning(
            "CLERMES_MCP_TOKEN is unset. HTTP transport will accept requests without "
            "auth. Bind localhost only or set a token."
        )
    import uvicorn

    # Per cfg.host/cfg.port. FastMCP's streamable_http_app() returns an ASGI app
    # mounted at /mcp. Token middleware is registered if a token is configured.
    app = _wrap_with_auth(mcp.streamable_http_app(), cfg.token)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")
    return 0


def _wrap_with_auth(app, token: str | None):
    if not token:
        return app

    async def middleware(scope, receive, send):
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        auth_header = headers.get(b"authorization", b"").decode("latin-1")
        if auth_header != f"Bearer {token}":
            await send({"type": "http.response.start", "status": 401, "headers": [
                (b"content-type", b"application/json"),
            ]})
            await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})
            return
        await app(scope, receive, send)

    return middleware


# silence unused import warnings during quick refactors
_ = os
