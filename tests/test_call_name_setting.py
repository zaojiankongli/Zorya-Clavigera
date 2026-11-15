"""称呼可以由人自己设定（审计 G-03 的最后一块）。

设计稿（character.md 的称呼列）要求「亲密 → 自定义」，可引擎此前只有两条路：
onboarding 的昵称、或聊天里说「叫我小策」（编码成 name 事实）。**设置里没有入口** ✗，
所以"自定义"只能靠某次聊天恰好说过 ✗。

这一片加的是**入口，不是第二个真相源** ✓：设置写入的是**和聊天同一种 name 事实**
（带一条 user_setting 证据 ✓），读取走**和提示词同一个解析器** ✓——
所以之后在聊天里说「叫我小策」**仍然会赢** ✓（一条事实，不是两份状态 ✓）。

本文件钉住：

- 没有事实时，读到的是 onboarding 昵称（fallback ✓）；
- 设置之后读到设置的名字 ✓，而且**证据行有来源** ✓；
- **之后聊天里的纠正会覆盖设置** ✓（不是两份状态 ✓）；
- 空白 / 太长 / 控制字符被拒 ✓。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio

from sora.cognition.store import CognitionStore
from sora.ipc.handlers.self_model import (
    CALL_NAME_MAX_CHARS,
    relationship_call_name_get,
    relationship_call_name_set,
)
from sora.protocol import CommandType, Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


class _Onboarding:
    def __init__(self, nickname: str | None) -> None:
        self._nickname = nickname

    async def snapshot(self) -> SimpleNamespace:
        return SimpleNamespace(nickname=self._nickname)


class _Ctx:
    def __init__(self, cognition: CognitionStore, nickname: str | None = "阿策") -> None:
        self.cognition = cognition
        self.onboarding = _Onboarding(nickname)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "call-name.db")
    await apply_migrations(engine)
    cognition = CognitionStore(engine)
    yield {"engine": engine, "cognition": cognition, "ctx": _Ctx(cognition)}
    await dispose_engine(engine)


def _set_envelope(name: str) -> Envelope:
    return Envelope(
        type=CommandType.RELATIONSHIP_CALL_NAME_SET,
        payload={"name": name},
    )


def _get_envelope() -> Envelope:
    return Envelope(type=CommandType.RELATIONSHIP_CALL_NAME_GET)


async def test_without_a_fact_the_onboarding_nickname_is_used(rig) -> None:
    reply = await relationship_call_name_get(rig["ctx"], _get_envelope())
    assert reply.type == "relationship.call_name"
    assert reply.payload["name"] == "阿策"


async def test_the_setting_writes_a_real_name_fact(rig) -> None:
    ctx = rig["ctx"]
    ctx.onboarding = _Onboarding(None)  # prove the answer is not the fallback
    reply = await relationship_call_name_set(ctx, _set_envelope("小策"))
    assert reply.type == "relationship.call_name"
    assert reply.payload["name"] == "小策"
    read = await relationship_call_name_get(ctx, _get_envelope())
    assert read.payload["name"] == "小策"
    # The write is sourced: a name with no evidence could never be retired.
    async with rig["engine"].connect() as conn:
        from sqlalchemy import text

        rows = (
            await conn.execute(
                text("SELECT source FROM evidence_events WHERE source = 'user_setting'")
            )
        ).all()
    assert rows


async def test_a_later_chat_correction_still_wins(rig) -> None:
    """**一条事实，不是两份状态**：聊天里纠正会覆盖设置。"""

    ctx = rig["ctx"]
    await relationship_call_name_set(ctx, _set_envelope("小策"))
    evidence = await rig["cognition"].append_evidence(
        content="用户说以后叫他阿策", source="p119-test"
    )
    await rig["cognition"].upsert_assertion(
        subject="user",
        predicate="name",
        object="阿策",
        source_evidence_id=evidence,
        confidence=1.0,
    )
    read = await relationship_call_name_get(ctx, _get_envelope())
    assert read.payload["name"] == "阿策"


async def test_bad_names_are_refused(rig) -> None:
    for bad in ("   ", "长" * (CALL_NAME_MAX_CHARS + 1), "小\u0000策"):
        reply = await relationship_call_name_set(rig["ctx"], _set_envelope(bad))
        assert reply.type == "error", bad
        assert reply.payload["code"] == "invalid_name"

class _BrokenOnboarding:
    """快照读不出来：模拟 onboarding 存储真的坏了。"""

    async def snapshot(self) -> SimpleNamespace:
        raise RuntimeError("onboarding snapshot unreadable")


async def test_a_broken_nickname_read_fails_instead_of_calling_her_anything(
    rig,
) -> None:
    """昵称的兜底来源读坏了要失败：静默当成「没有昵称」会让她换一种叫法。"""

    ctx = SimpleNamespace(cognition=rig["cognition"], onboarding=_BrokenOnboarding())
    with pytest.raises(RuntimeError):
        await relationship_call_name_get(ctx, _get_envelope())
