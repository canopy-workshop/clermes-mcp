"""Shared fixtures. Every test uses a sandbox CLERMES_HOME under tmp_path."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from clermes_mcp.config import Config, load_config

REPO_ROOT = Path(__file__).resolve().parents[1]
STUB_BIN = REPO_ROOT / "examples" / "stub-clermes"


@pytest.fixture
def clermes_home(tmp_path: Path) -> Path:
    home = tmp_path / "clermes"
    for sub in ("done", "disputes", "announcing", "halt", "locks", "assigned", "logs", "workers"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    (home / "registry").mkdir(parents=True, exist_ok=True)
    fleet = {
        "workers": {
            "alpha": {"workdir": str(tmp_path / "wa"), "tmux_session": "stub-alpha"},
            "beta": {"workdir": str(tmp_path / "wb"), "tmux_session": "stub-beta"},
        }
    }
    (home / "registry" / "fleet.json").write_text(json.dumps(fleet))
    # Install the stub dispatcher inside the fake home so tests run hermetically.
    shutil.copy(STUB_BIN, home / "clermes")
    (home / "clermes").chmod(0o755)
    return home


@pytest.fixture
def cfg(clermes_home: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("CLERMES_HOME", str(clermes_home))
    monkeypatch.delenv("CLERMES_BIN", raising=False)
    monkeypatch.delenv("CLERMES_MCP_TOKEN", raising=False)
    monkeypatch.setenv("CLERMES_MCP_ROLE", "operator")
    monkeypatch.setenv("CLERMES_MCP_HOST", "127.0.0.1")
    monkeypatch.setenv("CLERMES_MCP_PORT", "9675")
    monkeypatch.setenv("CLERMES_MCP_MODE", "blocking")
    return load_config()
