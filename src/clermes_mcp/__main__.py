"""CLI entry point: serve, tools, doctor."""

from __future__ import annotations

import argparse
import json
import sys

from .config import load_config
from .doctor import run_doctor


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="clermes-mcp",
        description="MCP server that wraps the Clermes worker-fleet dispatcher.",
    )
    sub = p.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="run the MCP server")
    serve.add_argument("--transport", choices=["http", "stdio"], default="http")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)

    sub.add_parser("tools", help="print every tool's JSON schema")
    sub.add_parser("doctor", help="diagnose the environment")

    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    cfg = load_config()

    if args.command == "doctor" or args.command is None and len(sys.argv) == 1:
        return run_doctor(cfg)

    if args.command == "doctor":
        return run_doctor(cfg)

    if args.command == "tools":
        from .server import build_tool_schemas
        sys.stdout.write(json.dumps(build_tool_schemas(cfg), indent=2) + "\n")
        return 0

    if args.command == "serve":
        from .server import serve
        if args.host:
            cfg.host = args.host
        if args.port:
            cfg.port = args.port
        return serve(cfg, transport=args.transport)

    sys.stderr.write("clermes-mcp: no command given. Try 'clermes-mcp doctor'.\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
