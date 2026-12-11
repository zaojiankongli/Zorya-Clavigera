"""共同经历能被提起——你记下的里程碑，她接得到（P-68）。

temporal-rituals §7：TemporalLandmark 是「两个人一起经历过的事」——共同项目开始／完成、
第一次相识、你明确说的纪念日、关系修复、她自己的作品完成、年度回顾。

C3（2026-09-17）把 landmark **存下来了** ✓，IPC 上也有 `temporal.landmark.add` ✓；
但**没有人**把它接进提示 ✓——她看不见任何一行 ✓。记下来的那件事于是只是一行没人读的表 ✓。

这一片补上「接得到」那一半：

- 提示里**带着你们共同经历过的事** ✓（她才可能提起 ✓）；
- 安静的日子**不添一行** ✓（没有 store、没有记录 → 没有这一行 ✓）；
- 装配**登记了这一步** ✓（登记了却没有 handler → 装配期就拒绝 ✓）；
- 记下来的那件事走的是**真的 IPC 那条路** ✓（不是只有测试写得进去 ✓）。

**不自动等于庆祝**（§7）：提示里那一句写的是「可以顺着说，别当成庆祝」✓。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.ipc.server import CoreContext, handle_command
from sora.presence.temporal import TemporalRitualStore
from sora.protocol.messages import Envelope
from sora.runtime import contributors as contrib
from sora.runtime.prompt import PromptAssemblyRegistry, PromptAssemblySpec
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
PROMPT = REPO / "core" / "src" / "sora" / "runtime" / "prompt.py"
RUNS = REPO / "core" / "src" / "sora" / "runtime" / "runs.py"


@pytest_asyncio.fixture
async def temporal(tmp_path: Path):
    eng = await create_engine(tmp_path / "temporal-prompt.db")
    await apply_migrations(eng)
    yield TemporalRitualStore(eng)
    await dispose_engine(eng)


def _ctx(temporal: TemporalRitualStore, tmp_path: Path) -> CoreContext:
    async def health() -> bool:
        return True

    return CoreContext(
        token="t",
        data_dir=str(tmp_path),
        health_fn=health,
        temporal=temporal,
    )


async def test_the_prompt_carries_the_landmarks(temporal: TemporalRitualStore) -> None:
    """Without this she can never mention one -- and then it is only a row."""
    await temporal.record_landmark(label="第一次完成引导", kind="milestone")
    line = await contrib.shared_landmarks(temporal, "还记得第一次完成引导那会儿吗？")
    assert line is not None
    assert "第一次完成引导" in line
    # It is a shared thing, not a celebration (temporal-rituals §7).
    assert "别当成庆祝" in line


async def test_a_quiet_day_adds_no_line(temporal: TemporalRitualStore) -> None:
    """No store, no record, no line (the quiet discipline)."""
    assert await contrib.shared_landmarks(None, "今天天气怎么样") is None
    assert await contrib.shared_landmarks(temporal, "今天天气怎么样") is None
    # A landmark with no name is a row nobody can mention.
    await temporal.record_landmark(label="   ", kind="milestone")
    assert await contrib.shared_landmarks(temporal, "今天天气怎么样") is None


async def test_an_unrelated_message_does_not_carry_a_landmark(
    temporal: TemporalRitualStore,
) -> None:
    """每轮无条件摆进提示词的共同历史会变成播报：没碰上的不提。"""
    await temporal.record_landmark(label="第一次完成引导", kind="milestone")
    assert await contrib.shared_landmarks(temporal, "今天天气怎么样") is None
    assert await contrib.shared_landmarks(temporal, "晚饭吃什么好") is None


async def test_the_landmark_is_reachable_through_the_ipc(
    temporal: TemporalRitualStore, tmp_path: Path
) -> None:
    """The runtime path, not only the store: the person can record one."""
    ctx = _ctx(temporal, tmp_path)
    reply = await handle_command(
        ctx, Envelope(type="temporal.landmark.add", payload={"label": "第一次完成引导"})
    )
    assert reply.type == "temporal.state"
    assert reply.payload["landmark"]["label"] == "第一次完成引导"

    listed = await handle_command(ctx, Envelope(type="temporal.landmark.list", payload={}))
    assert listed.type == "temporal.state"
    assert any(item["label"] == "第一次完成引导" for item in listed.payload["landmarks"])

    # What the person recorded through IPC is what she can reach.
    line = await contrib.shared_landmarks(temporal, "还记得第一次完成引导那会儿吗？")
    assert line is not None and "第一次完成引导" in line


def test_the_prompt_assembly_knows_the_step() -> None:
    """A registered step with no handler fails the assembly -- so it must be there."""
    source = PROMPT.read_text(encoding="utf-8")
    assert '"temporal.landmarks"' in source
    runs = RUNS.read_text(encoding="utf-8")
    assert '"temporal.landmarks": lambda text: _c.shared_landmarks' in runs
    registry = PromptAssemblyRegistry.from_specs(
        [
            PromptAssemblySpec(
                "temporal.landmarks",
                44,
                kind="shared_landmark",
                section="episodes",
                priority=40,
                required=False,
                instruction_class="memory_fact",
                stability="volatile",
            )
        ]
    )
    assert registry.select(["temporal.landmarks"])[0].id == "temporal.landmarks"


def test_the_step_drops_before_the_open_episodes() -> None:
    """A tight window drops the landmarks first, not the open episodes (§7)."""
    from sora.runtime.prompt import DEFAULT_PROMPT_ASSEMBLY_REGISTRY

    by_id = {spec.id: spec for spec in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs}
    landmarks = by_id["temporal.landmarks"]
    episodes = by_id["episodes.list_open"]
    assert landmarks.section == episodes.section
    assert landmarks.priority < episodes.priority
    assert landmarks.required is False


def test_a_tight_section_drops_the_landmarks_not_the_episodes() -> None:
    """Both sit in the episodes section, so they share one budget.

    The landmarks are the softer thing -- when that section runs out, they
    are the ones that go, and the open episodes stay.
    """
    from sora.runtime.context import ContextItem, PromptContextBuilder

    episodes = ContextItem(
        item_id="episodes.list_open",
        kind="shared_episode",
        content="E" * 3000,
        section="episodes",
        priority=55,
    )
    landmarks = ContextItem(
        item_id="temporal.landmarks",
        kind="shared_landmark",
        content="L" * 200,
        section="episodes",
        priority=40,
    )
    result = PromptContextBuilder().build("base", (landmarks, episodes))
    assert "episodes.list_open" in result.included_ids
    assert "temporal.landmarks" not in result.included_ids
    assert ("temporal.landmarks", "section_budget") in result.drop_reasons
