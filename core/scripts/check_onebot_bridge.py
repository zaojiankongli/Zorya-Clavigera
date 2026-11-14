# SnowLuma <-> Core OneBot 接入自检（只读，不改动任何文件）。
#
# 运行: uv run python scripts/check_onebot_bridge.py
#       uv run python scripts/check_onebot_bridge.py --config-only
#
# 读 onebot.json 核对 wsClient 配置与 token；默认还探测 Core 网关的
# /onebot/ws 路由：匿名连接须被拒，带 token 的连接须能握手。
# token 用 secrets.compare_digest 比较，不进输出。

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import secrets
import socket

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus

DEFAULT_CONFIG = pathlib.Path(r"D:\SnowLuma\config\onebot.json")
DEFAULT_PORT = 18791
EXPECTED_ROLE = "Universal"
EXPECTED_FORMAT = "array"


def _local_token() -> str:
    from sora.config import provider_env_file_settings

    return (
        os.environ.get("SORA_ONEBOT_TOKEN", "")
        or provider_env_file_settings().get("SORA_ONEBOT_TOKEN", "")
        or ""
    ).strip()


def expected_url(port: int) -> str:
    return f"ws://127.0.0.1:{port}/onebot/ws"


def _checks(config_path: pathlib.Path, port: int, token: str) -> list[tuple[str, bool, str]]:
    # (name, ok, detail)；detail 不携带凭据。
    out: list[tuple[str, bool, str]] = []
    if not config_path.is_file():
        return [("config file", False, f"missing: {config_path}")]
    out.append(("config file", True, str(config_path)))
    try:
        doc = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        out.append(("config json", False, f"{type(exc).__name__}: invalid JSON"))
        return out
    if not isinstance(doc, dict):
        out.append(("config json", False, "top level must be an object"))
        return out
    out.append(("config json", True, "parsed"))

    networks = doc.get("networks")
    clients = networks.get("wsClients") if isinstance(networks, dict) else None
    if not isinstance(clients, list):
        out.append(("wsClients", False, "networks.wsClients must be an array"))
        return out
    out.append(("wsClients", True, f"{len(clients)} entry(ies)"))

    target = expected_url(port)
    entry = next(
        (c for c in clients if isinstance(c, dict) and c.get("url") == target),
        None,
    )
    if entry is None:
        out.append(("sora wsClient", False, f"no entry with url {target}"))
        return out
    out.append(("sora wsClient", True, target))

    wanted_fields = (
        ("enabled", True),
        ("role", EXPECTED_ROLE),
        ("messageFormat", EXPECTED_FORMAT),
    )
    for key, wanted in wanted_fields:
        got = entry.get(key)
        out.append((f"wsClient.{key}", got == wanted, f"expected {wanted!r}"))

    if not token:
        out.append(("token", False, "SORA_ONEBOT_TOKEN is not configured locally"))
    else:
        remote = str(entry.get("accessToken", ""))
        ok = secrets.compare_digest(remote.encode("utf-8"), token.encode("utf-8"))
        out.append(("token", ok, "matches the local OneBot token" if ok else "mismatch"))
    return out


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.0):
            return True
    except OSError:
        return False


async def _connection_shape(url: str, token: str | None) -> str:
    # WS 路由先 accept 再按 token 关闭；只读一次帧就能区分「连着」与「被拒」。
    headers = {"Authorization": f"Bearer {token}"} if token else None
    try:
        async with connect(
            url, additional_headers=headers, open_timeout=1.0, close_timeout=1.0
        ) as ws:
            try:
                await asyncio.wait_for(ws.recv(), timeout=0.5)
                return "open"
            except ConnectionClosed as exc:
                return f"closed:{exc.rcvd.code if exc.rcvd else None}"
            except TimeoutError:
                return "open"
    except (OSError, InvalidHandshake, InvalidStatus, TimeoutError) as exc:
        return f"failed:{type(exc).__name__}"


async def _route_checks(port: int, token: str) -> list[tuple[str, bool, str]]:
    url = expected_url(port)
    anonymous = await _connection_shape(url, None)
    if anonymous.startswith("closed:"):
        out = [("anonymous WS", True, f"refused ({anonymous})")]
    elif anonymous.startswith("failed:"):
        out = [("anonymous WS", False, f"WS route unreachable ({anonymous})")]
    else:
        out = [("anonymous WS", False, f"the route accepted it ({anonymous})")]
    if not token:
        out.append(("authenticated WS", False, "SORA_ONEBOT_TOKEN is not configured locally"))
        return out
    authed = await _connection_shape(url, token)
    out.append(("authenticated WS", authed == "open", f"{url} ({authed})"))
    return out


def main(argv: list[str] | None = None) -> int:
    # P-378: 这个脚本会派生子进程，先钉临时根。
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    ap = argparse.ArgumentParser(description="Check the SnowLuma OneBot bridge")
    ap.add_argument("--config", type=pathlib.Path, default=DEFAULT_CONFIG)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--config-only", action="store_true", help="skip the Core probes")
    ap.add_argument("--token", default="", help="override the local OneBot token for checks")
    args = ap.parse_args(argv)
    token = (args.token or _local_token()).strip()
    checks = _checks(args.config, args.port, token)
    if not args.config_only:
        checks.append(("core gateway port", _port_open(args.port), f"127.0.0.1:{args.port}"))
        checks.extend(asyncio.run(_route_checks(args.port, token)))
    problems = 0
    for name, ok, detail in checks:
        print(f"[{'ok' if ok else 'FAIL'}] {name}: {detail}")
        if not ok:
            problems += 1
    if problems:
        print(f"ONEBOT_BRIDGE_CHECK_FAILED {problems} problem(s)")
        return 1
    print("ONEBOT_BRIDGE_CHECK_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
