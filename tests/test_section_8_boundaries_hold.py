"""规格 §8「当前不做」：这些边界在代码里必须还立着。"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "core" / "src" / "sora"


def _text(relative: str) -> str:
    return (CORE / relative).read_text(encoding="utf-8")


def test_the_core_binds_loopback_by_default() -> None:
    """ADR-06：默认只绑本机，公网网关不在这一期。"""

    main = _text("__main__.py")
    assert 'parser.add_argument("--host", default="127.0.0.1")' in main
    app = _text("app.py")
    assert 'host: str = "127.0.0.1"' in app


def test_there_is_no_multi_user_or_tenant_schema() -> None:
    """§8：首期不做多用户账号；库里不该出现租户分栏或用户表。

    注：`account_id` 在本仓库指 Provider 账号与网关机器人账号（Cloudflare、
    OneBot），不是多用户；这一条只查库结构与租户概念。
    """

    offenders: list[str] = []
    for path in CORE.rglob("*.py"):
        relative = str(path.relative_to(CORE)).replace("\\", "/")
        if "evaluation" in relative:
            continue
        text = path.read_text(encoding="utf-8")
        if "tenant_id" in text:
            offenders.append(f"{relative}: tenant_id")
        for table in ("users", "user_accounts", "accounts"):
            if re.search(rf"CREATE TABLE IF NOT EXISTS {table}\b", text):
                offenders.append(f"{relative}: table {table}")
    assert not offenders, f"出现了多用户/租户的库结构：{offenders}"


def test_the_outbound_broadcast_control_still_refuses_a_non_loopback_target() -> None:
    """§8 的反面：唯一会主动连出去的控制面（OBS）只连本机。"""

    broadcast = _text("capability/broadcast.py")
    assert "non_loopback_url" in broadcast
    assert re.search(r"def _is_loopback|loopback", broadcast)


def test_there_is_no_plugin_marketplace_surface() -> None:
    """§8：首期不做插件市场；IPC 命令表里不该有市场类命令。"""

    handlers = ""
    for path in (CORE / "ipc" / "handlers").rglob("*.py"):
        handlers += path.read_text(encoding="utf-8")
    for word in ("marketplace", "plugin_store", "plugin_install"):
        assert word not in handlers, f"IPC 里出现了插件市场命令：{word}"
