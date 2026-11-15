# 已声明、但壳的源码里没有写到名字的事件。两类含义完全不同，所以分两组登记：
#
# REPLY_TYPES_UNNAMED：处理器作为应答发出，壳的 request() 按 reply_to 认领，不写类型名。
# 壳确实会收到它们，只是源码里搜不到这个字符串；登记是为了让「搜不到」这件事有解释。
#
# PUSH_WITHOUT_LISTENER：回合在写入之后广播，当前没有任何窗口订阅。它们各自的原因写在
# 每一条旁边。要接消费者时，把它从这一组删掉；新声明一个没人读的推送，必须显式加进来。

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MESSAGES = ROOT / "core" / "src" / "sora" / "protocol" / "messages.py"
SHELL = ROOT / "shell" / "src"

REPLY_TYPES_UNNAMED = frozenset(
    {
        "activity.outcome",
        "agenda.state",
        "agreement.state",
        "care.state",
        "cognition.state",
        "energy.state",
        "gateway.state",
        "health.state",
        "index.state",
        "needs.state",
        "presence.state",
        "reflection.state",
        "sim.state",
    }
)

PUSH_WITHOUT_LISTENER = {
    # 记忆页是按需搜索（memory.search），跟着推送重跑会打断用户正在输入的查询；
    # 写入失败的 status: unavailable 目前只有日志接手。
    "memory.updated": "记忆页是按需搜索；失败状态只有日志",
    # 生活卡本来以推送的 core.snapshot_state 为准（snap.stage），这条推送对它是重复的。
    "relationship.updated": "生活卡读快照里的 stage",
    # 世界页在打开与切换时读取，聊天里记下的兴趣在下一次打开时已经在了。
    "world.updated": "世界页在打开时读取",
    # 敏感偏好只喂提示词与保护行为，当前没有任何页面读它。
    "care.updated": "当前没有对应的页面",
}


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
    """壳的源码里是否把这个名字当成一个完整词写出来。"""
    pattern = r"(?<![A-Za-z0-9_.])" + re.escape(event) + r"(?![A-Za-z0-9_.])"
    return re.search(pattern, text) is not None


def test_every_unread_event_is_classified() -> None:
    """出现一个既没读者、也没分类的声明事件就红。"""

    shell = _shell_text()
    classified = REPLY_TYPES_UNNAMED | set(PUSH_WITHOUT_LISTENER)
    unclassified = sorted(
        event
        for event in _declared_events()
        if not _has_reader(event, shell) and event not in classified
    )
    assert not unclassified, f"这些已声明事件在壳里没有引用，也没有分类：{unclassified}"


def test_the_registers_do_not_keep_entries_that_got_readers() -> None:
    """谁接上了读者就要从名单里删掉：名单与事实必须一致。"""

    shell = _shell_text()
    classified = REPLY_TYPES_UNNAMED | set(PUSH_WITHOUT_LISTENER)
    stale = sorted(event for event in classified if _has_reader(event, shell))
    assert not stale, f"这些事件已经有壳侧读者了，名单过期：{stale}"


def test_the_registers_only_name_declared_events() -> None:
    """名单里不许留已不在 EventType 里的名字。"""

    declared = _declared_events()
    gone = sorted((REPLY_TYPES_UNNAMED | set(PUSH_WITHOUT_LISTENER)) - declared)
    assert not gone, f"这些名字已不在 EventType 里：{gone}"


def test_every_push_entry_says_why_nobody_listens() -> None:
    """一条推送没人读必须写清原因，否则下一个人只能猜。"""

    for event, reason in PUSH_WITHOUT_LISTENER.items():
        assert reason.strip(), f"{event} 没有写原因"
