from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from sora.memory.contract import ForgetRequest, MemoryCandidate
from sora.memory.graphs import _graphs_from_rows
from sora.memory.invariants import (
    check_deletion_completeness,
    check_invariants,
    check_spread_monotonic,
)
from sora.memory.providers.independent.provider import IndependentMemoryProvider


def _row(**overrides):
    row = {
        "item_id": "item-1",
        "owner": "user",
        "subject": "user",
        "audience_json": '["private"]',
        "context": "private",
        "relation": "familiar",
        "sensitivity": "normal",
        "role": "friend",
    }
    row.update(overrides)
    return row


def test_valid_graphs_have_no_violations() -> None:
    graphs = _graphs_from_rows([_row()])
    assert check_invariants(graphs) == []


def test_public_sensitive_is_a_violation() -> None:
    graphs = _graphs_from_rows(
        [
            _row(
                audience_json='["public"]',
                context="live",
                sensitivity="sensitive",
            )
        ]
    )
    violations = check_invariants(graphs)
    assert any("uncertain_conservative" in item for item in violations)


def test_empty_audience_is_a_violation() -> None:
    graphs = _graphs_from_rows([_row(audience_json="[]")])
    violations = check_invariants(graphs)
    assert any("default_deny" in item for item in violations)


def test_public_outside_live_is_a_violation() -> None:
    graphs = _graphs_from_rows(
        [_row(audience_json='["public"]', context="private")]
    )
    violations = check_invariants(graphs)
    assert any("minimal_visibility" in item for item in violations)

def test_spread_shrink_is_a_violation() -> None:
    history = {"item-1": [["private"], ["private", "group:1"]]}
    violations = check_spread_monotonic(history, {"item-1": ["private"]})
    assert any("spread_irreversible" in item for item in violations)


def test_spread_growth_is_allowed() -> None:
    history = {"item-1": [["private"]]}
    violations = check_spread_monotonic(
        history, {"item-1": ["private", "group:1"]}
    )
    assert violations == []


@pytest.mark.asyncio
async def test_deletion_completeness_flags_remaining_embeddings(tmp_path) -> None:
    db_path = tmp_path / "memory.db"
    provider = IndependentMemoryProvider(db_path)
    await provider.open()
    try:
        item_id = await provider.remember(
            MemoryCandidate(
                type="fact",
                scope="private",
                privacy="private",
                claim={
                    "subject": "用户",
                    "predicate": "喜欢",
                    "object": "咖啡",
                    "value": "咖啡",
                },
                narrative="用户喜欢喝咖啡",
                source="test",
            )
        )
        assert item_id is not None
        await provider.forget(ForgetRequest(ids=(item_id,)))
        assert await check_deletion_completeness(db_path) == []
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO memory_embeddings (item_id, model, vector) "
                        "VALUES (:item_id, 'test', '[]')"
                    ),
                    {"item_id": item_id},
                )
        finally:
            await engine.dispose()
        violations = await check_deletion_completeness(db_path)
        assert any("deletion_completeness" in item for item in violations)
    finally:
        await provider.close()
