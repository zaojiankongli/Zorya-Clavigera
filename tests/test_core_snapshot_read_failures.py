"""core.snapshot 的每一段读失败都要留一条警告：安静地变成 null 与「本来就是空」是两件事。"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from sora.ipc.handlers.system import core_snapshot


class _Conversations:
    async def snapshot(self, conversation_id):
        return {}


class _BrokenMood:
    async def current_mood(self):
        raise RuntimeError("mood store offline")

    async def recent_emotions(self, limit: int = 3):
        return []


def _ctx(**overrides):
    values = dict(
        conversations=_Conversations(),
        gateway=None,
        presentation=SimpleNamespace(to_payload=lambda: {}),
        model_profile="offline-v1",
        voice_profile="disabled",
        providers={},
        committer=None,
        onboarding=None,
        cognition=None,
        emotion=_BrokenMood(),
        relationship=None,
        goals=None,
        culture=None,
        reflection=None,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


async def test_a_failed_snapshot_read_is_logged(caplog) -> None:
    """读坏了仍然是 null（一条坏读数不该掀翻整张快照），但要有日志可追。"""

    with caplog.at_level(logging.WARNING):
        reply = await core_snapshot(_ctx(), SimpleNamespace(payload={}))

    assert reply.payload["mood"] is None
    assert "mood read failed" in caplog.text
    assert reply.payload["presentation"] == {}
