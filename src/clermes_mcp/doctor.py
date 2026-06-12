"""Diagnose the environment: paths, dispatcher, dependencies."""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass

from .config import Config, load_config


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


def _check_home(cfg: Config) -> Check:
    if not cfg.home.exists():
        return Check("clermes_home", False, f"{cfg.home} does not exist")
    if not cfg.home.is_dir():
        return Check("clermes_home", False, f"{cfg.home} is not a directory")
    return Check("clermes_home", True, str(cfg.home))


def _check_dispatcher(cfg: Config) -> Check:
    if cfg.bin is None:
        return Check(
            "dispatcher_bin",
            False,
            "no clermes dispatcher found (CLERMES_BIN, $CLERMES_HOME/clermes, or PATH)",
        )
    if not cfg.bin.is_file():
        return Check("dispatcher_bin", False, f"{cfg.bin} is not a file")
    return Check("dispatcher_bin", True, str(cfg.bin))


def _check_registry(cfg: Config) -> Check:
    if not cfg.registry_file.is_file():
        return Check(
            "registry",
            False,
            f"{cfg.registry_file} missing — the dispatcher needs a fleet registry",
        )
    return Check("registry", True, str(cfg.registry_file))


def _check_protocol_dirs(cfg: Config) -> Check:
    missing = []
    for name, path in [
        ("done", cfg.done_dir),
        ("disputes", cfg.disputes_dir),
        ("announcing", cfg.announcing_dir),
        ("halt", cfg.halt_dir),
        ("locks", cfg.locks_dir),
        ("assigned", cfg.assigned_dir),
    ]:
        if not path.is_dir():
            missing.append(name)
    if missing:
        return Check(
            "protocol_dirs",
            False,
            "missing protocol dirs (run the dispatcher once to create them): "
            + ", ".join(missing),
        )
    return Check("protocol_dirs", True, "done disputes announcing halt locks assigned")


def _check_dependencies() -> Check:
    missing = []
    try:
        import mcp  # noqa: F401
    except ImportError:
        missing.append("mcp")
    try:
        import pydantic  # noqa: F401
    except ImportError:
        missing.append("pydantic")
    if missing:
        return Check(
            "python_deps",
            False,
            "missing python packages (pip install clermes-mcp[dev]): " + ", ".join(missing),
        )
    return Check("python_deps", True, "mcp + pydantic present")


def _check_system_tools(cfg: Config) -> Check:
    # The dispatcher needs jq + tmux on the host running the worker fleet, but
    # the MCP server itself does not. Surface them as advisory.
    missing = [t for t in ("jq", "tmux") if not shutil.which(t)]
    if missing:
        return Check(
            "system_tools",
            True,
            f"advisory: dispatcher will need {', '.join(missing)} on the host running workers",
        )
    return Check("system_tools", True, "jq + tmux on PATH")


def run_doctor(cfg: Config | None = None) -> int:
    cfg = cfg or load_config()
    checks = [
        _check_home(cfg),
        _check_dispatcher(cfg),
        _check_registry(cfg),
        _check_protocol_dirs(cfg),
        _check_dependencies(),
        _check_system_tools(cfg),
    ]
    failed = 0
    for c in checks:
        mark = "OK  " if c.ok else "FAIL"
        sys.stdout.write(f"[{mark}] {c.name}: {c.detail}\n")
        if not c.ok:
            failed += 1
    sys.stdout.write(f"\nrole: {cfg.role}    host: {cfg.host}    port: {cfg.port}\n")
    if cfg.token is None:
        sys.stdout.write("token: (none) — HTTP transport will warn at startup\n")
    else:
        sys.stdout.write("token: set\n")
    return 0 if failed == 0 else 2
