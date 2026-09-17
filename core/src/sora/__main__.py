from __future__ import annotations

import argparse
import asyncio
import sys

from sora.app import run_forever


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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
