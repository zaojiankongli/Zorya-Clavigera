"""提示词只带与这句话有关的东西：关系史、反思、纪念日、进行中的经历。

这四行此前每轮无条件进提示词：对方说「在吗」，提示词里也摆着「你们认识第 N 天、
聊过 X 轮」、三条与话题无关的反思、五条纪念日、两段进行中的经历。产物是播报，
代价是用户事实在同一个预算里被挤掉。

本文件钉住：

- 判定是确定性的（中文 bigram 字面重合），不调用任何模型；
- 关系史只在对方问起这段关系时出现（认识多久、聊过多少、一起做成过几件）；
- 反思、纪念日、进行中的经历只在对方这句话沾边时出现；
- 随口一句话不产生这四行；
- 真回合的提示词里同样成立。

判定宁严勿宽：漏掉一条旧事只是没提，每轮播报会把回复拉向「我们之前那个」。

Nothing here runs a Provider.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.episode import EpisodeStore
from sora.cognition.reflection import ReflectionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.store import CognitionStore
from sora.ports.model import ModelChunk
from sora.presence.temporal import TemporalRitualStore
from sora.runtime import contributors as contrib
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "prompt-relevance.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    yield {
        "conversations": conversations,
        "relationship": relationship,
        "cognition": CognitionStore(engine),
        "reflection": ReflectionStore(engine),
        "temporal": TemporalRitualStore(engine),
        "episodes": EpisodeStore(engine),
    }
    await dispose_engine(engine)


def test_two_shared_phrases_are_a_topic() -> None:
    assert contrib.shares_topic("还记得第一次完成引导吗", "第一次完成引导")
    assert not contrib.shares_topic("晚饭吃什么", "第一次完成引导")


def test_a_short_material_needs_one_shared_phrase() -> None:
    assert contrib.shares_topic("面试又没过", "面试")
    assert not contrib.shares_topic("晚饭吃什么", "面试")


def test_pronouns_alone_are_not_a_topic() -> None:
    assert not contrib.shares_topic("我们聊聊", "我们之间的那些事")
    assert not contrib.shares_topic("今天怎么样", "今天他走了")


def test_material_without_content_is_not_a_topic() -> None:
    assert not contrib.shares_topic("第一次完成引导", "")
    assert not contrib.shares_topic("", "第一次完成引导")


def test_only_a_count_question_about_us_asks_about_us() -> None:
    assert contrib.asks_about_us("我们认识多久了")
    assert contrib.asks_about_us("聊过多少轮了")
    assert not contrib.asks_about_us("在吗")
    assert not contrib.asks_about_us("你回来多久了")


async def _reflection(rig, text_content: str) -> None:
    evidence = await rig["cognition"].append_evidence(
        content="用户说面试又没过", source="prompt-relevance-test"
    )
    await rig["reflection"].add_reflection(
        kind="observation",
        text_content=text_content,
        evidence=[f"evidence:{evidence}"],
    )


async def _episode(rig, *, title: str, summary: str) -> None:
    evidence = await rig["cognition"].append_evidence(
        content=summary, source="prompt-relevance-test"
    )
    await rig["episodes"].create_episode(
        title=title,
        evidence_refs=[f"evidence:{evidence}"],
        summary=summary,
    )


async def test_a_reflection_rides_along_only_when_the_topic_matches(rig) -> None:
    """她私下的念头与这句话无关时不占提示词。"""

    await _reflection(rig, "面试这件事他每次都特别紧张")
    line = await contrib.reflection_list(rig["reflection"], "面试又没过，特别烦")
    assert line is not None
    assert "特别紧张" in line
    assert await contrib.reflection_list(rig["reflection"], "晚饭吃什么") is None


async def test_a_landmark_rides_along_only_when_the_topic_matches(rig) -> None:
    """纪念日不是播报：没碰上的不提。"""

    await rig["temporal"].record_landmark(label="第一次完成引导", kind="milestone")
    line = await contrib.shared_landmarks(
        rig["temporal"], "还记得第一次完成引导那会儿吗？"
    )
    assert line is not None and "第一次完成引导" in line
    assert await contrib.shared_landmarks(rig["temporal"], "晚饭吃什么") is None


async def test_an_open_episode_rides_along_only_when_the_topic_matches(rig) -> None:
    """一段没聊到的共同经历会把回复拉向「我们之前那个」。"""

    await _episode(
        rig,
        title="共同故事第三版",
        summary="在写一个关于灯塔的故事",
    )
    line = await contrib.open_episodes(rig["episodes"], "共同故事第三版写到哪了")
    assert line is not None and "共同故事第三版" in line
    assert await contrib.open_episodes(rig["episodes"], "晚饭吃什么") is None


class _CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.systems.append(str(kwargs["system"]))
        yield ModelChunk(text="收到。", done=True)


async def _turn(rig, model: _CapturingModel, text_value: str) -> str:
    runs = RunController(
        rig["conversations"],
        model,
        _noop,
        relationship=rig["relationship"],
        reflection=rig["reflection"],
        temporal=rig["temporal"],
        episodes=rig["episodes"],
    )
    started = await runs.send(conversation_id=None, text=text_value)
    active = runs._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=10)
    return model.systems[-1] if model.systems else ""


async def _noop(kind: str, payload: dict) -> None:
    return None


async def test_a_plain_hello_carries_none_of_the_standing_lines(rig) -> None:
    """**真回合**：随口一句话，四行都不在提示词里。"""

    await _reflection(rig, "面试这件事他每次都特别紧张")
    await rig["temporal"].record_landmark(label="第一次完成引导", kind="milestone")
    await _episode(
        rig,
        title="共同故事第三版",
        summary="在写一个关于灯塔的故事",
    )
    model = _CapturingModel()
    system = await _turn(rig, model, "在吗")
    assert "近期反思" not in system
    assert "你们一起经历过的事" not in system
    assert "当前共同经历" not in system
    assert "相处的事实" not in system


async def test_a_question_about_us_carries_the_numbers(rig) -> None:
    """**真回合**：问起这段关系，那几个数才进提示词。"""

    await rig["conversations"].insert_message(
        conversation_id=await rig["conversations"].create_conversation(title="对话"),
        role="user",
        content="在",
    )
    model = _CapturingModel()
    system = await _turn(rig, model, "我们认识多久了？")
    assert "相处的事实" in system
    assert "第 1 天" in system