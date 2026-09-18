from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.conversation import ConversationStore
from sora.application.life import GoalLifeStore, InitiativeStore
from sora.application.onboarding import OnboardingService
from sora.capability.skills import SkillGrowthStore
from sora.capability.tools import ToolRuntime
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.simulation import SimulationStore
from sora.cognition.store import CognitionStore
from sora.cognition.world import AttentionStore, EntityRegistry, Metacognition
from sora.cognition.world_learning import WorldLearningStore
from sora.config import resolve_paths
from sora.continuity.vault import Vault
from sora.inner.culture import SharedCultureStore
from sora.inner.inner_life import InnerLifeStore
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.model import OfflineModel
from sora.presence.temporal import TemporalRitualStore
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe


@pytest_asyncio.fixture
async def ctx(tmp_path: Path):
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    cognition = CognitionStore(engine)
    vault = Vault(paths.vault_path)
    onboarding = OnboardingService(engine=engine, paths=paths, vault=vault, sqlite_vec="disabled")
    await onboarding.ensure_schema()

    async def health() -> bool:
        return await health_probe(engine)

    core = CoreContext(
        token="integration-token",
        data_dir=str(paths.data),
        health_fn=health,
        onboarding=onboarding,
        conversations=conversations,
        cognition=cognition,
        entities=EntityRegistry(engine),
        attention=AttentionStore(engine),
        metacog=Metacognition(engine),
        activity=None,
        indexing=EmbeddingIndexStore(engine, cognition=cognition),
        emotion=AppraisalEmotionStore(engine),
        relationship=SelfRelationshipStore(engine),
        goals=GoalLifeStore(engine),
        initiatives=InitiativeStore(engine),
        temporal=TemporalRitualStore(engine),
        culture=SharedCultureStore(engine),
        inner=InnerLifeStore(engine),
        world=WorldLearningStore(engine),
        skills=SkillGrowthStore(engine),
        simulation=SimulationStore(engine),
        model_profile="offline-v1",
    )
    core.runs = RunController(
        conversations,
        OfflineModel(),
        emit=core.emit,
        cognition=cognition,
        emotion=core.emotion,
        relationship=core.relationship,
        culture=core.culture,
        world=core.world,
        inner=core.inner,
    )
    core.tools = ToolRuntime(conversations, core.emit, data_dir=paths.data)
    yield core
    await dispose_engine(engine)


def _auth(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "integration-token"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"


def test_ipc_culture_inner_world_skill_sim(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "integration-token"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "culture.meme.add",
                "payload": {"text": "猫猫点头"},
            }
        )
        st = ws.receive_json()
        assert st["type"] == "culture.state"
        assert st["payload"]["meme"]["text"] == "猫猫点头"
        ws.send_json({"v": 1, "revision": 0, "type": "culture.meme.list", "payload": {}})
        st = ws.receive_json()
        assert st["payload"]["memes"]
        ws.send_json({"v": 1, "revision": 0, "type": "inner.list", "payload": {}})
        st = ws.receive_json()
        assert st["type"] == "inner.state"
        ws.send_json({"v": 1, "revision": 0, "type": "world.interest.list", "payload": {}})
        st = ws.receive_json()
        assert st["type"] == "world.state"
        ws.send_json({"v": 1, "revision": 0, "type": "skill.list", "payload": {}})
        st = ws.receive_json()
        assert st["type"] == "skill.state"
        ws.send_json({"v": 1, "revision": 0, "type": "sim.list", "payload": {}})
        st = ws.receive_json()
        assert st["type"] == "sim.state"
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "temporal.landmark.add",
                "payload": {"label": "第一次完成引导"},
            }
        )
        st = ws.receive_json()
        assert st["type"] == "temporal.state"
        assert st["payload"]["landmark"]["label"]


async def test_conversation_ingests_meme_interest(ctx: CoreContext) -> None:
    runs = ctx.runs
    started = await runs.send(conversation_id=None, text="记住这个梗：猫猫点头，我对天文很感兴趣")
    task = runs._active.get(started["run_id"])
    if task:
        await task.task
    memes = await ctx.culture.list_memes()
    interests = await ctx.world.list_interests()
    assert any("猫猫点头" in m["text"] for m in memes)
    assert any(i["topic"] == "天文" for i in interests)
