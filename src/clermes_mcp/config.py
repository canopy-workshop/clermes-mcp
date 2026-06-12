"""Configuration & path resolution.

Every value resolves from env first, optional config.yaml second, built-in default last.
Nothing is hardcoded so a fresh user with their own CLERMES_HOME can run the server.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

Role = Literal["operator", "worker"]
Mode = Literal["blocking", "async"]
Transport = Literal["http", "stdio"]

DEFAULT_PORT = 9675
DEFAULT_HOST = "127.0.0.1"
DEFAULT_ROLE: Role = "operator"
DEFAULT_MODE: Mode = "blocking"

DEFAULT_VOICE_PREAMBLE = (
    "If this task produces a public artifact, follow the repository's CLAUDE.md voice rules."
)


@dataclass
class Config:
    home: Path
    bin: Path | None
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    token: str | None = None
    role: Role = DEFAULT_ROLE
    mode: Mode = DEFAULT_MODE
    voice_preamble: str = DEFAULT_VOICE_PREAMBLE
    # The optional config.yaml is loaded for path overrides; the rest is informational.
    raw_yaml: dict = field(default_factory=dict)

    @property
    def done_dir(self) -> Path:
        return self.home / "done"

    @property
    def disputes_dir(self) -> Path:
        return self.home / "disputes"

    @property
    def announcing_dir(self) -> Path:
        return self.home / "announcing"

    @property
    def halt_dir(self) -> Path:
        return self.home / "halt"

    @property
    def locks_dir(self) -> Path:
        return self.home / "locks"

    @property
    def assigned_dir(self) -> Path:
        return self.home / "assigned"

    @property
    def logs_dir(self) -> Path:
        return self.home / "logs"

    @property
    def workers_dir(self) -> Path:
        return self.home / "workers"

    @property
    def registry_file(self) -> Path:
        return self.home / "registry" / "fleet.json"


def _expand(path: str | os.PathLike[str]) -> Path:
    return Path(os.path.expanduser(os.path.expandvars(str(path)))).resolve()


def _read_yaml(home: Path) -> dict:
    cfg_file = home / "config.yaml"
    if not cfg_file.is_file():
        return {}
    try:
        data = yaml.safe_load(cfg_file.read_text()) or {}
        if not isinstance(data, dict):
            return {}
        return data
    except yaml.YAMLError:
        return {}


def _resolve_bin(home: Path, env_bin: str | None) -> Path | None:
    if env_bin:
        path = _expand(env_bin)
        return path if path.exists() else None
    local = home / "clermes"
    if local.is_file() and os.access(local, os.X_OK):
        return local
    which = shutil.which("clermes")
    return Path(which) if which else None


def _resolve_voice_preamble(home: Path) -> str:
    file = home / "voice-preamble.txt"
    if file.is_file():
        try:
            text = file.read_text().strip()
            if text:
                return text
        except OSError:
            pass
    return DEFAULT_VOICE_PREAMBLE


def _coerce_role(value: str | None) -> Role:
    if value and value.lower() == "worker":
        return "worker"
    return "operator"


def _coerce_mode(value: str | None) -> Mode:
    if value and value.lower() == "async":
        return "async"
    return "blocking"


def load_config(env: dict[str, str] | None = None) -> Config:
    e = dict(os.environ if env is None else env)
    home_raw = e.get("CLERMES_HOME") or "~/.clermes"
    home = _expand(home_raw)

    yaml_data = _read_yaml(home)
    yaml_paths = yaml_data.get("paths", {}) if isinstance(yaml_data.get("paths"), dict) else {}
    if "CLERMES_HOME" not in e and isinstance(yaml_paths.get("home"), str):
        home = _expand(yaml_paths["home"])

    bin_path = _resolve_bin(home, e.get("CLERMES_BIN"))

    host = e.get("CLERMES_MCP_HOST") or DEFAULT_HOST
    port_raw = e.get("CLERMES_MCP_PORT")
    try:
        port = int(port_raw) if port_raw else DEFAULT_PORT
    except ValueError:
        port = DEFAULT_PORT

    token = e.get("CLERMES_MCP_TOKEN") or None
    role = _coerce_role(e.get("CLERMES_MCP_ROLE"))
    mode = _coerce_mode(e.get("CLERMES_MCP_MODE"))
    preamble = _resolve_voice_preamble(home)

    return Config(
        home=home,
        bin=bin_path,
        host=host,
        port=port,
        token=token,
        role=role,
        mode=mode,
        voice_preamble=preamble,
        raw_yaml=yaml_data,
    )
