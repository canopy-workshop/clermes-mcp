"""Subprocess wrapper around the bash Clermes dispatcher.

One async function per subcommand. Every call passes argv as a list. We
never use shell=True, so worker briefs with quotes, newlines, and shell
metacharacters can't escape the process boundary.

The dispatcher's `set -euo pipefail` will sometimes exit 1 with empty stdout
when a sub-pipeline fails before producing output. We treat that case as a
soft error and surface a hint.
"""

from __future__ import annotations

import asyncio
import json
import shlex
from dataclasses import dataclass

from .config import Config
from .models import DispatcherCall


class DispatcherError(RuntimeError):
    def __init__(self, message: str, call: DispatcherCall):
        super().__init__(message)
        self.call = call


@dataclass
class Dispatcher:
    cfg: Config

    async def _run(self, *args: str, timeout: float | None = 30.0) -> DispatcherCall:
        if self.cfg.bin is None:
            raise DispatcherError(
                "no clermes dispatcher configured (set CLERMES_BIN or place "
                "the dispatcher at $CLERMES_HOME/clermes)",
                DispatcherCall(ok=False, returncode=-1, stdout="", stderr="bin missing"),
            )

        argv = [str(self.cfg.bin), *args]
        env = {
            "CLERMES_HOME": str(self.cfg.home),
            "PATH": _safe_path(),
            "HOME": str(self.cfg.home.parent),
            "LANG": "C.UTF-8",
        }

        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(), timeout=timeout
            )
        except TimeoutError as exc:
            raise DispatcherError(
                f"dispatcher timed out after {timeout}s on: {shlex.join(argv)}",
                DispatcherCall(ok=False, returncode=-1, stdout="", stderr="timeout"),
            ) from exc

        stdout = stdout_bytes.decode("utf-8", errors="replace")
        stderr = stderr_bytes.decode("utf-8", errors="replace")
        rc = proc.returncode if proc.returncode is not None else -1

        hint: str | None = None
        if rc != 0 and not stdout.strip():
            hint = (
                "dispatcher exited non-zero with empty stdout. Likely a pipefail bail. "
                "Check stderr and try the subcommand directly."
            )

        return DispatcherCall(
            ok=(rc == 0), returncode=rc, stdout=stdout, stderr=stderr, hint=hint
        )

    # ── one-line wrappers per real subcommand ────────────────────────

    async def list(self) -> DispatcherCall:
        return await self._run("list")

    async def health(self, worker: str) -> DispatcherCall:
        return await self._run("health", worker)

    async def snapshot(self) -> DispatcherCall:
        return await self._run("snapshot")

    async def snapshot_json(self) -> dict:
        call = await self._run("snapshot")
        if not call.ok:
            raise DispatcherError(
                f"snapshot failed: rc={call.returncode}\n{call.stderr}", call
            )
        try:
            return json.loads(call.stdout)
        except json.JSONDecodeError as exc:
            raise DispatcherError(
                f"snapshot did not return JSON: {exc}\n{call.stdout[:400]}", call
            ) from exc

    async def spawn(self, worker: str) -> DispatcherCall:
        return await self._run("spawn", worker, timeout=60.0)

    async def spawn_all(self) -> DispatcherCall:
        return await self._run("spawn-all", timeout=120.0)

    async def send(self, worker: str, prompt: str) -> DispatcherCall:
        # `send` paste-buffers the prompt into the pane; it returns quickly.
        return await self._run("send", worker, prompt, timeout=60.0)

    async def capture(self, worker: str, lines: int = 80) -> DispatcherCall:
        return await self._run("capture", worker, str(lines))

    async def kill(self, worker: str) -> DispatcherCall:
        return await self._run("kill", worker)

    async def heal(self) -> DispatcherCall:
        return await self._run("heal", timeout=120.0)


def _safe_path() -> str:
    # Mirror what Hermes hands MCP subprocesses: just enough PATH for the
    # dispatcher to find jq, tmux, claude, jq, etc. without leaking the parent
    # environment wholesale.
    return ":".join(
        [
            "/usr/local/sbin",
            "/usr/local/bin",
            "/usr/sbin",
            "/usr/bin",
            "/sbin",
            "/bin",
            f"{_home_local_bin()}",
        ]
    )


def _home_local_bin() -> str:
    import os

    return os.path.expanduser("~/.local/bin")
