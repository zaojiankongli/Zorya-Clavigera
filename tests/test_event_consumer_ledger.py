"""声明的事件里，当前没有壳侧引用的那一批要登记在册：新增这样的类型不许悄悄长出来。"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MESSAGES = ROOT / "core" / "src" / "sora" / "protocol" / "messages.py"
SHELL = ROOT / "shell" / "src"

#: 已声明、但壳里没有引用的事件类型。它们由处理器作为应答发出，或由回合在写入后推送；
#: 当前没有任何窗口读它们（数据在各自的下一次读取里取回）。登记在这里的作用是：
#: 新声明一个同样没人读的类型必须显式加进来，于是「先声明、还没人读」是一次决定，
#: 不是一次疏忽。给其中任何一条接上消费者时，也要把它从这份名单里删掉。
DECLARED_WITHOUT_SHELL_READER = frozenset(
    {
        "activity.outcome",
        "agenda.state",
        "agreement.state",
        "care.state",
        "care.updated",
        "cognition.state",
        "energy.state",
        "gateway.state",
        "health.state",
        "index.state",
        "memory.updated",
        "needs.state",
        "presence.state",
        "project.updated",
        "reflection.state",
        "relationship.updated",
        "sim.state",
        "world.updated",
    }
)


def _declared_events() -> set[str]:
    text = MESSAGES.read_text(encoding="utf-8")
    block = text.split("class EventType(StrEnum):", 1)[1].split("\nclass ", 1)[0]
    return set(re.findall(r'= "([a-z_][a-z_.]*)"', block))


def _shell_text() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8")
        for path in SHELL.rglob("*")
        if path.suffix in {".ts", ".vue"}
    )


def _has_reader(event: str, text: str) -> bool:
    """Whether the shell names this event as a whole token.

    The lookarounds matter: ``user_presence.state`` contains ``presence.state``,
    and a plain substring search would call an unconsumed event consumed.
    """
    pattern = r"(?<![A-Za-z0-9_.])" + re.escape(event) + r"(?![A-Za-z0-9_.])"
    return re.search(pattern, text) is not None


def test_only_the_registered_events_lack_a_shell_reader() -> None:
    """新出现一个没人读的声明类型就红：要么接消费者，要么登记并写明为什么。"""

    shell = _shell_text()
    unread = {event for event in _declared_events() if not _has_reader(event, shell)}
    unregistered = sorted(unread - DECLARED_WITHOUT_SHELL_READER)
    assert not unregistered, (
        "这些已声明的事件在壳里没有引用，也没有登记：" f"{unregistered}"
    )


def test_the_register_does_not_keep_entries_that_got_consumers() -> None:
    """名单必须与事实同步：谁接上了消费者，就要从名单里删掉。"""

    shell = _shell_text()
    stale = sorted(
        event for event in DECLARED_WITHOUT_SHELL_READER if _has_reader(event, shell)
    )
    assert not stale, f"这些事件已经有壳侧消费者了，名单过期：{stale}"


def test_the_register_only_names_declared_events() -> None:
    """名单里不许留已经被删掉的事件名。"""

    gone = sorted(DECLARED_WITHOUT_SHELL_READER - _declared_events())
    assert not gone, f"这些名字已不在 EventType 里：{gone}"
