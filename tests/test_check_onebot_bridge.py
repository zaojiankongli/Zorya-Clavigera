# SnowLuma <-> Core OneBot 接入自检脚本的门（只读、不改用户文件）。

from __future__ import annotations

import importlib.util
import json
import socket
from pathlib import Path

import pytest
from websockets.asyncio.server import serve

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "core" / "scripts" / "check_onebot_bridge.py"
TOKEN = "local-bridge-token-value"
PORT = 18791


def _module():
    spec = importlib.util.spec_from_file_location("_check_onebot_bridge", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entry(**changes):
    entry = {
        "name": "sora",
        "enabled": True,
        "url": f"ws://127.0.0.1:{PORT}/onebot/ws",
        "role": "Universal",
        "accessToken": TOKEN,
        "messageFormat": "array",
        "reportSelfMessage": False,
    }
    entry.update(changes)
    return entry


def _config(tmp_path: Path, clients) -> Path:
    path = tmp_path / "onebot.json"
    path.write_text(
        json.dumps({"networks": {"wsClients": clients}}, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def test_a_complete_bridge_passes_every_check(tmp_path: Path, capsys) -> None:
    module = _module()
    path = _config(tmp_path, [_entry(), {"name": "astrbot", "url": "ws://127.0.0.1:6199/ws"}])
    checks = module._checks(path, PORT, TOKEN)
    assert all(ok for _name, ok, _detail in checks)
    assert module.main(
        ["--config", str(path), "--port", str(PORT), "--config-only", "--token", TOKEN]
    ) == 0
    out = capsys.readouterr().out
    assert "ONEBOT_BRIDGE_CHECK_OK" in out
    assert TOKEN not in out, "token 不进输出"


@pytest.mark.parametrize(
    "changes,expected_name",
    [
        ({"enabled": False}, "wsClient.enabled"),
        ({"role": "EventOnly"}, "wsClient.role"),
        ({"messageFormat": "string"}, "wsClient.messageFormat"),
        ({"accessToken": "different-token"}, "token"),
    ],
)
def test_a_bad_entry_names_the_failing_check(
    tmp_path: Path, changes: dict, expected_name: str
) -> None:
    module = _module()
    path = _config(tmp_path, [_entry(**changes)])
    checks = module._checks(path, PORT, TOKEN)
    failed = [name for name, ok, _detail in checks if not ok]
    assert expected_name in failed


def test_a_missing_sora_entry_is_reported(tmp_path: Path) -> None:
    module = _module()
    path = _config(tmp_path, [{"name": "astrbot", "url": "ws://127.0.0.1:6199/ws"}])
    failed = [name for name, ok, _detail in module._checks(path, PORT, TOKEN) if not ok]
    assert failed == ["sora wsClient"]


def test_a_bad_config_shape_is_reported(tmp_path: Path) -> None:
    module = _module()
    raw = tmp_path / "onebot.json"
    raw.write_text("{not json", encoding="utf-8")
    assert any(not ok for _n, ok, _d in module._checks(raw, PORT, TOKEN))
    no_clients = _config(tmp_path, None)
    failed = [name for name, ok, _d in module._checks(no_clients, PORT, TOKEN) if not ok]
    assert "wsClients" in failed


def test_the_local_token_is_required(tmp_path: Path) -> None:
    module = _module()
    path = _config(tmp_path, [_entry()])
    failed = [name for name, ok, _d in module._checks(path, PORT, "") if not ok]
    assert failed == ["token"]


def test_the_port_probe_sees_a_real_listener() -> None:
    module = _module()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        assert module._port_open(port) is True
    assert module._port_open(port) is False


def test_the_main_exit_code_follows_the_checks(tmp_path: Path, capsys) -> None:
    module = _module()
    path = _config(tmp_path, [_entry(accessToken="different-token")])
    assert module.main(
        ["--config", str(path), "--port", str(PORT), "--config-only", "--token", TOKEN]
    ) == 1
    out = capsys.readouterr().out
    assert "ONEBOT_BRIDGE_CHECK_FAILED" in out
    assert TOKEN not in out and "different-token" not in out


@pytest.mark.asyncio
async def test_ws_probe_checks_authentication() -> None:
    """真 WS 服务：匿名连接被 1008 关闭，带 token 的连接保持打开。"""

    module = _module()

    async def handler(ws):
        auth = ws.request.headers.get("Authorization", "")
        if auth != f"Bearer {TOKEN}":
            await ws.close(code=1008, reason="unauthorized")
            return
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        checks = await module._route_checks(port, TOKEN)
    assert all(ok for _name, ok, _detail in checks), checks


@pytest.mark.asyncio
async def test_ws_probe_fails_when_the_route_accepts_anonymous_connections() -> None:
    """路由不鉴权时匿名项必须报出来。"""

    module = _module()

    async def handler(ws):
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        checks = await module._route_checks(port, TOKEN)
    failed = [name for name, ok, _detail in checks if not ok]
    assert "anonymous WS" in failed


@pytest.mark.asyncio
async def test_ws_probe_reports_a_port_without_a_ws_route() -> None:
    """TCP 端口开着却没有 WS 路由时两项都报出来。"""

    module = _module()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        checks = await module._route_checks(port, TOKEN)
    assert all(not ok for _name, ok, _detail in checks), checks

