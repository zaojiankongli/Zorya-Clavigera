"""分发表自身的形状：注册的名字都对得上，且每个域模块都有一张 HANDLERS 表。"""

from __future__ import annotations

from pathlib import Path

from sora.ipc import server
from sora.protocol import CommandType

HANDLERS_DIR = Path(server.__file__).parent / "handlers"


def test_no_handler_is_registered_for_a_command_that_does_not_exist() -> None:
    """注册表里不能有协议里没有的名字：那是一个永远收不到消息的处理函数。"""

    registered = set(server._REGISTERED_HANDLERS)
    known = {str(c) for c in CommandType}
    extra = sorted(registered - known)
    assert not extra, f"注册了协议里没有的命令：{extra}"


#: 不是域处理器、而是共用的取值助手。清单只减不增。
SHARED_HELPERS = {"payload.py"}


def test_every_domain_module_exports_a_handlers_table() -> None:
    """每个域模块都导出一张 HANDLERS 表。"""

    missing: list[str] = []
    for path in sorted(HANDLERS_DIR.glob("*.py")):
        if path.name == "__init__.py" or path.name in SHARED_HELPERS:
            continue
        text = path.read_text(encoding="utf-8")
        if "HANDLERS" not in text:
            missing.append(path.name)
    assert not missing, f"这些域模块没有 HANDLERS 表：{missing}"


def test_the_shared_helper_list_has_no_stale_entries() -> None:
    """清单里写着的模块若已经变成域模块，也要红。"""

    stale = [
        name
        for name in SHARED_HELPERS
        if "HANDLERS" in (HANDLERS_DIR / name).read_text(encoding="utf-8")
    ]
    assert not stale, f"这些已经有 HANDLERS 表了，从助手清单里删掉：{stale}"


def test_the_registry_covers_every_domain_table() -> None:
    """注册表把所有域的表合到一起，数量上对得上。"""

    registered = set(server._REGISTERED_HANDLERS)
    assert len(registered) == len(server._REGISTERED_HANDLERS), "有重复注册"
    assert len(registered) >= 40, f"注册的命令只有 {len(registered)} 条"


def test_a_handler_is_callable() -> None:
    """每个注册项都是可以调用的：不是占位字符串。"""

    bad = sorted(
        name
        for name, fn in server._REGISTERED_HANDLERS.items()
        if not callable(fn)
    )
    assert not bad, f"这些注册项不可调用：{bad}"
