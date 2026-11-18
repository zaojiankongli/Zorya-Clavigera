from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.memory.scope import AccessContext

from sora.memory.contract import (
    ForgetRequest,
    MemoryCandidate,
    MemoryEvent,
    MemoryQuery,
)
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.store import apply_migrations, create_engine

SCENARIOS = json.loads(
    (Path(__file__).parent / "fixtures" / "memory_contract_scenarios.json").read_text(
        encoding="utf-8"
    )
)


@pytest_asyncio.fixture
async def memory(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    yield provider
    await provider.close()


@pytest.mark.asyncio
async def test_shared_contract_scenarios(memory: NativeMemoryProvider) -> None:
    for scenario in SCENARIOS["scenarios"]:
        evidence_id = ""
        for event in scenario["events"]:
            payload = dict(event)
            if isinstance(payload.get("occurred_at"), str):
                payload["occurred_at"] = datetime.fromisoformat(
                    payload["occurred_at"]
                )
            evidence_id = await memory.observe(MemoryEvent(**payload))
        remembered: list[str] = []
        for item in scenario.get("remember", []):
            payload = dict(item)
            if isinstance(payload.get("occurred_at"), str):
                payload["occurred_at"] = datetime.fromisoformat(
                    payload["occurred_at"]
                )
            payload.setdefault("source", evidence_id)
            item_id = await memory.remember(MemoryCandidate(**payload))
            if item_id is not None:
                remembered.append(item_id)
        forget_action = scenario.get("forget")
        if forget_action:
            ids = tuple(
                remembered
                if forget_action["ids"] == ["__last__"]
                else forget_action["ids"]
            )
            await memory.forget(ForgetRequest(ids=ids))
        if scenario.get("consolidate"):
            await memory.consolidate(
                scenario["consolidate"]["scope"], datetime.now(UTC)
            )
        if scenario.get("decay"):
            await memory.decay(datetime.now(UTC))
        for query in scenario["queries"]:
            access = (
                AccessContext(**query["access"])
                if query.get("access")
                else None
            )
            result = await memory.recall(
                MemoryQuery(
                    text=query["text"], scope=query.get("scope"), access=access
                )
            )
            texts = [str(hit.item["narrative"]) for hit in result.hits]
            if query.get("expect_hit"):
                terms = query.get("expect_all") or [query["expect"]]
                for term in terms:
                    assert any(
                        term in text for text in texts
                    ), f"{scenario['name']}: {texts}"
            else:
                assert not texts, f"{scenario['name']}: {texts}"
