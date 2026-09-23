from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.application.conversation import ConversationStore
from sora.cognition.care_identity import CareStore
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.episode import EpisodeStore
from sora.cognition.indexing import EmbeddingIndexStore, pack_f32
from sora.cognition.prospective import ProspectiveStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.retrieval import (
    PREDICATE_PROTOTYPES,
    encode_fact_for_embedding,
    encode_query_for_embedding,
)
from sora.cognition.store import CognitionStore
from sora.cognition.world import EntityRegistry
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class ScriptedEmbedding:
    def __init__(self, vector: list[float]) -> None:
        self.vector = vector
        self.calls: list[str] = []

    async def embed(self, text_value: str) -> list[float]:
        self.calls.append(text_value)
        return self.vector


class MappedEmbedding:
    def __init__(self, mapping: dict[str, list[float]], default: list[float]) -> None:
        self.mapping = mapping
        self.default = default
        self.calls: list[str] = []

    async def embed(self, text_value: str) -> list[float]:
        self.calls.append(text_value)
        return self.mapping.get(text_value, self.default)


class CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        yield ModelChunk(text="收到。", done=True)


@pytest_asyncio.fixture
async def env(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    events: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        events.append((kind, payload))

    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    committer = CognitiveCommitter(engine)
    emotion = AppraisalEmotionStore(engine)
    relationship = SelfRelationshipStore(engine)
    activity = ActivityStore(engine)
    episodes = EpisodeStore(engine)
    entities = EntityRegistry(engine)
    care = CareStore(engine)
    model = CapturingModel()
    runs = RunController(
        store,
        model,
        emit,
        cognition=cog,
        emotion=emotion,
        relationship=relationship,
        activity=activity,
        care=care,
        committer=committer,
        episodes=episodes,
        entities=entities,
    )
    yield engine, store, cog, committer, runs, events, emotion, activity, episodes
    for rid in list(runs._active):
        await runs.cancel(rid)
    await dispose_engine(engine)


STORY_TRIGGER = "我们一起写个关于小猫的故事吧"


async def _send(env, text_in: str) -> None:
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    started = await runs.send(conversation_id=None, text=text_in)
    await runs._active[started["run_id"]].task


async def test_context_assembly_adds_entity_time_and_episode_without_vectors(env) -> None:
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    entity = await runs._entities.resolve_or_create("阿策")
    evidence = await cog.append_evidence(content="我叫阿策", source="test")
    await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=evidence
    )
    created = await episodes.create_episode(
        title="小猫故事", evidence_refs=[f"evidence:{evidence}"]
    )
    await _send(env, "最早阿策在小猫故事里怎么称呼")
    async with engine.connect() as conn:
        raw = (
            await conn.execute(
                text(
                    "SELECT candidates_json FROM memory_retrieval_traces "
                    "ORDER BY rowid DESC LIMIT 1"
                )
            )
        ).scalar_one()
    payload = json.loads(raw)
    context = payload[-1]["context"]
    assert entity["entity_id"] in context["entities"]
    assert created["episode_id"] in context["episodes"]
    assert context["vector"] == "disabled"
    assert any(item.get("candidate_kind") == "time" for item in payload if isinstance(item, dict))


async def test_configured_embedding_reorders_only_fts_selection(env) -> None:
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    from sora.config import PROVIDER_STATUS

    day1 = await cog.append_evidence(content="第一天我叫阿策", source="day-1")
    old = await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=day1
    )
    day3 = await cog.append_evidence(content="第三天改叫小策", source="day-3")
    current = await cog.upsert_assertion(
        subject="user", predicate="name", object="小策", source_evidence_id=day3
    )
    assert old is not None and current is not None
    indexing = EmbeddingIndexStore(engine, cognition=cog)
    await indexing.ensure_space()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO embedding_cache
                    (cache_id, space_id, generation, target_type, target_id,
                     vector, source_revision, updated_at)
                VALUES ('stale-name', 'assertions-v1', 1, 'assertion', :tid,
                        :vec, 0, '2026-09-22T00:00:00+00:00')
                """
            ),
            {"tid": old.id, "vec": pack_f32([1.0, 0.0])},
        )
    await indexing.enqueue_upsert(
        space_id="assertions-v1",
        target_type="assertion",
        target_id=current.id,
        vector=[0.1, 0.2],
    )
    await indexing.drain_outbox()
    embedder = ScriptedEmbedding([1.0, 0.0])
    runs._indexing = indexing
    runs._embedding = embedder
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        await _send(env, "现在怎么称呼")
        await _send(env, "这个人落脚在哪")
        await _send(env, "这个人喜欢什么颜色")
        assert embedder.calls == [encode_query_for_embedding("现在怎么称呼")]
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"
    async with engine.connect() as conn:
        raw = (
            await conn.execute(
                text(
                    "SELECT candidates_json FROM memory_retrieval_traces "
                    "WHERE query = '现在怎么称呼' ORDER BY rowid DESC LIMIT 1"
                )
            )
        ).scalar_one()
    context = json.loads(raw)[-1]["context"]
    assert context["facts"] == [current.id]
    assert context["vector"] == "configured"
    assert context["vector_ids"] == [current.id]
    assert old.id not in context["vector_ids"]


async def test_configured_runtime_fills_encoded_fact_cache(env) -> None:
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    from sora.config import PROVIDER_STATUS

    embedder = ScriptedEmbedding([0.4, 0.5])
    indexing = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await indexing.ensure_space()
    runs._indexing = indexing
    runs._embedding = embedder
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        await _send(env, "我叫阿策")
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"
    hits = await cog.search_active("我叫什么名字")
    assert hits
    fact = hits[0]
    assert encode_fact_for_embedding(fact) in embedder.calls
    async with engine.connect() as conn:
        blob = (
            await conn.execute(
                text(
                    "SELECT vector FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND target_id = :id"
                ),
                {"id": fact.id},
            )
        ).scalar_one()
    assert blob == pack_f32([0.4, 0.5])


async def test_configured_runtime_rewrites_paraphrase_via_prototypes(env) -> None:
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    from sora.config import PROVIDER_STATUS

    day1 = await cog.append_evidence(content="第一天我叫阿策，喜欢茶", source="day-1")
    old = await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=day1
    )
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=day1
    )
    day2 = await cog.append_evidence(content="第二天改口喜欢咖啡，不喜欢茶", source="day-2")
    coffee = await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=day2
    )
    tea_dislike = await cog.upsert_assertion(
        subject="user", predicate="dislikes", object="茶", source_evidence_id=day2
    )
    day3 = await cog.append_evidence(content="第三天改叫小策", source="day-3")
    current = await cog.upsert_assertion(
        subject="user", predicate="name", object="小策", source_evidence_id=day3
    )
    extra = await cog.append_evidence(content="职业是工程师，家里有金鱼", source="day-4")
    await cog.upsert_assertion(
        subject="user", predicate="works_as", object="工程师", source_evidence_id=extra
    )
    await cog.upsert_assertion(
        subject="user", predicate="has_pet", object="金鱼", source_evidence_id=extra
    )
    assert old is not None and coffee is not None and current is not None
    assert tea_dislike is not None
    mapping = {
        "人家平时怎么叫她": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "现在怎么称呼": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "她以前别人怎么叫": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "最早怎么称呼": [-1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "她平常爱吃啥": [0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "喜欢的东西是什么": [0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "平常爱吃什么": [0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "喜欢吃什么": [0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "平常喝什么": [0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "她今年多大了": [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
        "今年几岁": [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
        "她做什么工作": [0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0],
        "做什么工作": [0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0],
        "她不爱吃啥": [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0],
        "不喜欢的东西是什么": [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0],
        "不爱吃什么": [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0],
        "讨厌吃什么": [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0],
        "她养了什么": [0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0],
        "养了什么": [0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0],
        "家里养什么": [0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0],
        "养了什么宠物": [0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0],
        "她喜欢什么季节": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0],
        "喜欢什么季节": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0],
        "爱什么季节": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0],
    }
    default = [0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1]
    for proto in PREDICATE_PROTOTYPES:
        for exemplar in proto.embed_texts:
            mapping.setdefault(exemplar, default)
    embedder = MappedEmbedding(mapping, default)
    indexing = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await indexing.ensure_space()
    runs._indexing = indexing
    runs._embedding = embedder
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        await _send(env, "人家平时怎么叫她")
        await _send(env, "她以前别人怎么叫")
        await _send(env, "她平常爱吃啥")
        await _send(env, "她今年多大了")
        await _send(env, "她做什么工作")
        await _send(env, "她不爱吃啥")
        await _send(env, "她养了什么")
        await _send(env, "她喜欢什么季节")
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    async def _context(query: str) -> dict[str, Any]:
        async with engine.connect() as conn:
            raw = (
                await conn.execute(
                    text(
                        "SELECT candidates_json FROM memory_retrieval_traces "
                        "WHERE query = :q ORDER BY rowid DESC LIMIT 1"
                    ),
                    {"q": query},
                )
            ).scalar_one()
        return json.loads(raw)[-1]["context"]

    name_ctx = await _context("人家平时怎么叫她")
    earliest_ctx = await _context("她以前别人怎么叫")
    likes_ctx = await _context("她平常爱吃啥")
    age_ctx = await _context("她今年多大了")
    job_ctx = await _context("她做什么工作")
    dislike_ctx = await _context("她不爱吃啥")
    pet_ctx = await _context("她养了什么")
    season_ctx = await _context("她喜欢什么季节")
    assert name_ctx["facts"] == [current.id]
    assert name_ctx["interpreted_as"] == "现在怎么称呼"
    assert earliest_ctx["facts"] == [old.id]
    assert earliest_ctx["interpreted_as"] == "最早怎么称呼"
    assert likes_ctx["facts"] == [coffee.id]
    assert likes_ctx["interpreted_as"] == "喜欢的东西是什么"
    assert age_ctx["facts"] == []
    assert age_ctx["interpreted_as"] is None
    assert job_ctx["facts"] == []
    assert job_ctx["interpreted_as"] == "做什么工作"
    assert dislike_ctx["facts"] == [tea_dislike.id]
    assert dislike_ctx["interpreted_as"] == "不喜欢的东西是什么"
    assert pet_ctx["facts"] == []
    assert pet_ctx["interpreted_as"] == "养了什么"
    assert season_ctx["facts"] == []
    assert season_ctx["interpreted_as"] == "喜欢什么季节"


class PromptCapturingModel:
    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.systems.append(str(kwargs.get("system") or ""))
        yield ModelChunk(text="收到。", done=True)


async def test_runtime_saves_cue_and_forgets_explicit_intention(env) -> None:
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    capturer = PromptCapturingModel()
    runs._model = capturer
    runs._intentions = ProspectiveStore(engine)
    await _send(env, "我喜欢猫。下次继续故事的时候提醒我问要不要写下一章")
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT intention_id, cue, action, status, source_evidence_id "
                    "FROM prospective_intentions"
                )
            )
        ).first()
        traces = (
            await conn.execute(
                text("SELECT owner FROM commit_traces WHERE owner = 'intention'")
            )
        ).first()
    assert row is not None
    assert row[1] == "继续故事"
    assert row[2] == "问要不要写下一章"
    assert row[3] == "open"
    assert traces is not None
    assert all("未完成的约定" not in prompt for prompt in capturer.systems)
    await _send(env, "我们继续故事吧")
    assert any("问要不要写下一章" in prompt for prompt in capturer.systems)
    likes = await cog.search_active("我喜欢猫")
    assert likes
    await cog.forget_assertion(likes[0].id)
    closed = await runs._intentions.get(row[0])
    assert closed["status"] == "forgotten"
    capturer.systems.clear()
    await _send(env, "我们继续故事吧")
    assert all("问要不要写下一章" not in prompt for prompt in capturer.systems)


async def test_shared_story_commits_episode_and_multi_perspective_appraisals(
    env,
) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    await _send(env, STORY_TRIGGER)
    # Shared project + episode + appraisals committed in one episode commit.
    projects = await activity.list_projects()
    assert len(projects) == 1
    open_eps = await episodes.list_open()
    assert len(open_eps) == 1
    detail = await episodes.get_episode(episode_id=open_eps[0]["episode_id"])
    assert detail is not None
    assert detail["activity_id"] == projects[0]["project_id"]
    assert detail["participants"] == ["user", "companion"]
    perspectives = {a["perspective"] for a in detail["appraisals"]}
    assert perspectives == {"companion", "inferred_user", "relationship"}
    story = await activity.get_project(projects[0]["project_id"])
    assert story is not None and story["current_version"] >= 1
    # Explanation trace names the episode owner and its evidence.
    traces = await committer.traces(limit=20)
    episode_traces = [t for t in traces if t["owner"] == "episode"]
    assert episode_traces
    assert all(t["evidence"] for t in episode_traces)
    # Desktop event carries project + episode.
    assert any(
        kind == "project.updated" and payload.get("episode_id") for kind, payload in events
    )


async def test_story_continues_across_days_on_same_episode(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    await _send(env, STORY_TRIGGER)
    open_eps = await episodes.list_open()
    assert len(open_eps) == 1
    eid = open_eps[0]["episode_id"]
    before = await episodes.get_episode(episode_id=eid)
    n_evidence = len(before["evidence"])
    # "Next day": a fresh store view over the same DB restores the open episode.
    fresh = EpisodeStore(engine)
    restored = await fresh.list_open()
    assert len(restored) == 1 and restored[0]["episode_id"] == eid
    # Continue with a new evidence ref and a companion contribution.
    e2 = await cog.append_evidence(
        content="第二天继续写，小猫学会了飞", source="conversation.send", kind="user_turn"
    )
    cont = await fresh.continue_episode(episode_id=eid, evidence_refs=[f"evidence:{e2}"])
    assert cont is not None
    after = await fresh.get_episode(episode_id=eid)
    assert len(after["evidence"]) == n_evidence + 1
    # Closing is idempotent-ish: closed episode leaves the open list.
    closed = await fresh.close_episode(episode_id=eid)
    assert closed is not None and closed["status"] == "closed"
    assert await fresh.list_open() == []


async def test_reappraisal_is_append_only_and_never_overwrites(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    ev = await cog.append_evidence(content="一次具体分歧", source="test", kind="user_turn")
    ep = await episodes.create_episode(
        title="分歧事件", evidence_refs=[f"evidence:{ev}"], participants=["user", "companion"]
    )
    first = await emotion.add_episode_appraisal(
        episode_id=ep["episode_id"],
        perspective="companion",
        pleasantness=-0.6,
        meaning="当时认为严重",
    )
    second = await emotion.add_episode_appraisal(
        episode_id=ep["episode_id"],
        perspective="companion",
        pleasantness=0.1,
        meaning="后来理解了",
        supersedes_id=first["appraisal_id"],
    )
    assert second["revision"] == first["revision"] + 1
    rows = await emotion.list_episode_appraisals(episode_id=ep["episode_id"])
    assert len(rows) == 2  # both kept, append-only
    assert rows[0]["pleasantness"] == -0.6  # old value not overwritten
    assert rows[1]["supersedes_id"] == first["appraisal_id"]
    assert rows[0]["status"] == "active" and rows[1]["status"] == "active"
    # Invalid perspectives rejected.
    with pytest.raises(ValueError):
        await emotion.add_episode_appraisal(
            episode_id=ep["episode_id"], perspective="bogus", pleasantness=0.0
        )


async def test_forget_invalidates_episode_and_its_appraisals(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    # One turn with both an assertion and a story trigger share one evidence id.
    await _send(env, "我喜欢咖啡。我们一起写个故事吧")
    beans = await cog.search_active("咖啡")
    assert beans, "coffee assertion should exist"
    bean = beans[0]
    open_eps = await episodes.list_open()
    assert len(open_eps) == 1
    eid = open_eps[0]["episode_id"]
    async with engine.connect() as conn:
        active = (
            await conn.execute(
                text("SELECT COUNT(*) FROM appraisals WHERE episode_id = :id AND status='active'"),
                {"id": eid},
            )
        ).scalar_one()
    assert active >= 1
    # Forget the coffee fact -> shared evidence tombstoned -> episode and
    # appraisals are invalidated together.
    assert await cog.forget_assertion(bean.id)
    ep = await episodes.get_episode(episode_id=eid)
    assert ep is not None and ep["status"] == "invalidated"
    assert await cog.is_tombstoned("episode", eid)
    async with engine.connect() as conn:
        active = (
            await conn.execute(
                text("SELECT COUNT(*) FROM appraisals WHERE episode_id = :id AND status='active'"),
                {"id": eid},
            )
        ).scalar_one()
    assert active == 0
    # Continuing an invalidated episode is rejected.
    with pytest.raises(ValueError):
        await episodes.continue_episode(
            episode_id=eid, evidence_refs=[f"evidence:{bean.source_evidence_id}"]
        )
    # Same-day re-learning creates a fresh episode, not resurrection.
    assert await episodes.list_open() == []


async def test_story_framing_does_not_become_user_facts(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    await _send(env, "我们一起写个故事吧，主角是巨龙")
    facts = await cog.user_model_facts()
    assert all(f["predicate"] not in {"likes", "dislikes", "name"} for f in facts)
    eps = await episodes.list_open()
    assert len(eps) == 1


async def test_replaying_episode_does_not_auto_reinforce_emotion(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    ev = await cog.append_evidence(content="负面共同经历", source="test", kind="user_turn")
    ep = await episodes.create_episode(
        title="低谷一起经历", evidence_refs=[f"evidence:{ev}"]
    )
    await emotion.add_episode_appraisal(
        episode_id=ep["episode_id"],
        perspective="companion",
        pleasantness=-0.8,
        meaning="共同低谷",
    )
    async with engine.connect() as conn:
        before = (
            await conn.execute(text("SELECT COUNT(*) FROM emotion_episodes"))
        ).scalar_one()
    # Reading the episode back is a read-only projection: no new emotion episode.
    detail = await episodes.get_episode(episode_id=ep["episode_id"])
    assert detail is not None and detail["appraisals"]
    async with engine.connect() as conn:
        after = (
            await conn.execute(text("SELECT COUNT(*) FROM emotion_episodes"))
        ).scalar_one()
    assert after == before


async def test_episode_requires_typed_existing_evidence(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, activity, episodes = env
    from sora.cognition.sources import SourceValidationError

    with pytest.raises(SourceValidationError):
        await episodes.create_episode(title="缺证据", evidence_refs=["evidence:no-such-id"])
    ev = await cog.append_evidence(content="真证据", source="test", kind="user_turn")
    ep = await episodes.create_episode(title="有证据", evidence_refs=[f"evidence:{ev}"])
    assert ep["status"] == "active"