from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
from pathlib import Path

from sora.app import run_forever


def _force_utf8_stdio() -> None:
    """Piped stdout defaults to the locale codec (GBK on zh-CN Windows); every
    consumer of READY lines and CLI JSON expects UTF-8, so pin it explicitly."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.reconfigure(encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sora-core", description="Sora companion core")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--cache-dir", default=None)
    parser.add_argument("--log-dir", default=None)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--token", default=None)
    parser.add_argument(
        "--enable-sqlite-vec",
        action="store_true",
        help="Load sqlite-vec extension when available",
    )
    parser.add_argument(
        "--migrate-prepare",
        metavar="NOTE",
        default=None,
        help="build a migration package from --data-dir and exit (no server)",
    )
    parser.add_argument(
        "--migrate-accept",
        metavar="PACKAGE_DIR",
        default=None,
        help="receive a migration package into --data-dir and exit (fresh dir only)",
    )
    parser.add_argument(
        "--migrate-token",
        default="",
        help="one-time handoff token for --migrate-accept",
    )
    return parser


async def _run_migration(args: argparse.Namespace) -> int:
    from sora.continuity.migration import run_accept_cli, run_prepare_cli

    if not args.data_dir:
        print("FAIL --data-dir is required for migration commands", file=sys.stderr)
        return 1
    if args.migrate_prepare is not None:
        out = await run_prepare_cli(Path(args.data_dir), note=args.migrate_prepare)
    else:
        if not args.migrate_token:
            print("FAIL --migrate-token is required for --migrate-accept", file=sys.stderr)
            return 1
        out = run_accept_cli(
            Path(args.data_dir), Path(args.migrate_accept), args.migrate_token, note="cli"
        )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    ok = bool(out.get("prepared") or out.get("accepted"))
    print("MIGRATE_OK" if ok else "MIGRATE_FAIL")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdio()
    args = build_parser().parse_args(argv)
    if args.migrate_prepare is not None and args.migrate_accept is not None:
        print(
            "FAIL --migrate-prepare and --migrate-accept are mutually exclusive",
            file=sys.stderr,
        )
        return 1
    if args.migrate_prepare is not None or args.migrate_accept is not None:
        return asyncio.run(_run_migration(args))
    try:
        asyncio.run(
            run_forever(
                data_dir=args.data_dir,
                cache_dir=args.cache_dir,
                log_dir=args.log_dir,
                host=args.host,
                port=args.port,
                token=args.token,
                enable_sqlite_vec=args.enable_sqlite_vec,
            )
        )
    except KeyboardInterrupt:
        # asyncio.run has already unwound cleanup and closed its event loop.
        # A normal serve-mode Ctrl+C must not become a frozen bootloader error.
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
