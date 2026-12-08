"""Command-line entry point: ``studio-mcp --root ~/Documents``."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .errors import StudioError
from .server import ServerConfig, build_server


def parse_roots(cli_roots: Sequence[str] | None, env_value: str | None) -> list[Path]:
    """``--root`` flags win; otherwise STUDIO_MCP_ROOTS (os.pathsep-separated)."""
    if cli_roots:
        return [Path(r).expanduser() for r in cli_roots]
    if env_value:
        return [Path(r).expanduser() for r in env_value.split(os.pathsep) if r.strip()]
    return []


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="studio-mcp",
        description="MCP server with local PDF tools and document search, confined to allowed folders.",
    )
    p.add_argument(
        "--root",
        action="append",
        metavar="DIR",
        help=f"Allowed directory (repeatable). Defaults to $STUDIO_MCP_ROOTS, separated by '{os.pathsep}'.",
    )
    p.add_argument("--read-only", action="store_true", help="Hide every tool that writes files.")
    p.add_argument(
        "--max-file-mb", type=float, default=100.0, help="Refuse input files larger than this (100)."
    )
    p.add_argument(
        "--max-text-chars", type=int, default=100_000, help="Cap on text returned by one extraction (100000)."
    )
    p.add_argument(
        "--cache-dir",
        metavar="DIR",
        default=os.environ.get("STUDIO_MCP_CACHE_DIR"),
        help="Persist the search index as JSON here (default: in memory only; env STUDIO_MCP_CACHE_DIR).",
    )
    p.add_argument("--http", action="store_true", help="Serve streamable HTTP instead of stdio.")
    p.add_argument("--host", default="127.0.0.1", help="HTTP bind address (127.0.0.1).")
    p.add_argument("--port", type=int, default=8765, help="HTTP port (8765).")
    p.add_argument("--version", action="version", version=f"studio-mcp {__version__}")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    roots = parse_roots(args.root, os.environ.get("STUDIO_MCP_ROOTS"))
    config = ServerConfig(
        roots=roots,
        read_only=args.read_only,
        max_file_mb=args.max_file_mb,
        max_text_chars=args.max_text_chars,
        cache_dir=Path(args.cache_dir).expanduser() if args.cache_dir else None,
    )
    try:
        server = build_server(config)
    except StudioError as exc:
        print(f"studio-mcp: {exc}", file=sys.stderr)
        return 2
    if args.http:
        server.run("streamable-http", host=args.host, port=args.port)
    else:
        server.run("stdio")
    return 0
