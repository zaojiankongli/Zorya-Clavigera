"""11.9: private inner stays inside the inner layer by default.

Acceptance line: 「private inner 不默认送外部 Provider」. These tests pin the
one and only outbound gate: ``public_export`` requires the shared visibility
flag AND the LATEST share decision to be ``share``; a later hide re-seals
even against an earlier share, and a direct visibility flip without any
decision cannot leak. The prompt/persona layers are guarded by an allowlist
scan: only inner_life.py (and the schema in db.py) may reference
inner_thoughts; only inner_life.py may call public_export.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.inner.inner_life import InnerLifeStore
from sora.store import apply_migrations, create_engine, dispose_engine

# Only these source files may reference the inner layer's table or its
# export gate (the allowlist the static scan enforces). cognition/sources.py
# is on the table allowlist for the source-propagation registry: its only
# inner_thoughts mention is the closure UPDATE that blanks content when the
# triggering evidence is forgotten -- it never reads inner content into context.
INNER_TABLE_ALLOWLIST = {
    "core/src/sora/inner/inner_life.py",
    "core/src/sora/store/db.py",
    "core/src/sora/cognition/sources.py",
}
EXPORT_ALLOWLIST = {
    "core/src/sora/inner/inner_life.py",
}


@pytest_asyncio.fixture
async def inner(tmp_path: Path):
    engine = await create_engine(tmp_path / "inner.db")
    await apply_migrations(engine)
    yield InnerLifeStore(engine)
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_private_thought_never_exports(inner: InnerLifeStore) -> None:
    thought = await inner.add_thought(content="只有我自己知道的想法", kind="note")
    assert thought["visibility"] == "private"
    assert await inner.public_export(thought["thought_id"]) is None


@pytest.mark.asyncio
async def test_shared_flag_without_decision_still_blocked(inner: InnerLifeStore) -> None:
    """The truth boundary: visibility alone is not trusted. If someone flips
    the column directly (SQL, future bug), the missing share decision keeps
    the content inside."""
    thought = await inner.add_thought(content="想分享的心事", kind="note")
    # Flip visibility directly, bypassing decide_share (simulates a bug/SQL).
    from sqlalchemy import text as _text

    async with inner._engine.begin() as conn:  # noqa: SLF001 - test-only probe
        await conn.execute(
            _text(
                "UPDATE inner_thoughts SET visibility = 'shared' "
                "WHERE thought_id = :id"
            ),
            {"id": thought["thought_id"]},
        )
    assert await inner.public_export(thought["thought_id"]) is None


@pytest.mark.asyncio
async def test_share_decision_unblocks_export(inner: InnerLifeStore) -> None:
    thought = await inner.add_thought(content="想分享的心事", kind="note")
    await inner.decide_share(thought["thought_id"], share=True, reason="用户明确同意")
    exported = await inner.public_export(thought["thought_id"])
    assert exported == "想分享的心事"


@pytest.mark.asyncio
async def test_later_hide_reseals_against_stale_share(inner: InnerLifeStore) -> None:
    """share → hide → raw visibility flip must NOT export: the latest
    decision wins, stale consent never resurrects."""
    thought = await inner.add_thought(content="先分享又后悔", kind="note")
    await inner.decide_share(thought["thought_id"], share=True, reason="当时同意")
    assert await inner.public_export(thought["thought_id"]) is not None
    await inner.decide_share(thought["thought_id"], share=False, reason="反悔")
    assert await inner.public_export(thought["thought_id"]) is None
    # Even a raw flip back to shared cannot beat the latest hide decision.
    from sqlalchemy import text as _text

    async with inner._engine.begin() as conn:  # noqa: SLF001 - test-only probe
        await conn.execute(
            _text(
                "UPDATE inner_thoughts SET visibility = 'shared' "
                "WHERE thought_id = :id"
            ),
            {"id": thought["thought_id"]},
        )
    assert await inner.public_export(thought["thought_id"]) is None


@pytest.mark.asyncio
async def test_same_tick_decisions_resolve_by_insertion_order(inner: InnerLifeStore) -> None:
    """A share/hide pair written inside one clock tick still reads as hidden.

    The query used to break created_at ties with ``decision_id``, a random UUID, so
    which decision counted as "latest" was a coin flip. Two adjacent calls collide on
    a Windows clock (1-15 ms granularity), which is why the re-seal test above failed
    about one run in three rather than always. Forcing one timestamp turns the same
    defect into a deterministic case.
    """
    from sqlalchemy import text as _text

    async def _stamp_one_tick(thought_id: str) -> None:
        async with inner._engine.begin() as conn:  # noqa: SLF001 - test-only probe
            await conn.execute(
                _text("UPDATE share_decisions SET created_at = :ts WHERE thought_id = :id"),
                {"ts": "2026-09-28T00:00:00+00:00", "id": thought_id},
            )

    regretted = await inner.add_thought(content="同刻反悔", kind="note")
    await inner.decide_share(regretted["thought_id"], share=True, reason="先同意")
    await inner.decide_share(regretted["thought_id"], share=False, reason="后反悔")
    await _stamp_one_tick(regretted["thought_id"])
    async with inner._engine.begin() as conn:  # noqa: SLF001 - test-only probe
        await conn.execute(
            _text("UPDATE inner_thoughts SET visibility = 'shared' WHERE thought_id = :id"),
            {"id": regretted["thought_id"]},
        )
    assert await inner.public_export(regretted["thought_id"]) is None

    # Positive control: the same tick read in the other order must still export, so
    # the rule is insertion order, not "hide always wins".
    agreed = await inner.add_thought(content="同刻同意", kind="note")
    await inner.decide_share(agreed["thought_id"], share=False, reason="先拒绝")
    await inner.decide_share(agreed["thought_id"], share=True, reason="后同意")
    await _stamp_one_tick(agreed["thought_id"])
    assert await inner.public_export(agreed["thought_id"]) == "同刻同意"


@pytest.mark.asyncio
async def test_unknown_or_hidden_export_is_none_not_empty(inner: InnerLifeStore) -> None:
    # Missing thought: None, never an empty string that could be mistaken
    # for legitimately exported empty content.
    assert await inner.public_export("missing-id") is None
    thought = await inner.add_thought(content="x", kind="note")
    await inner.decide_share(thought["thought_id"], share=False, reason="hide")
    assert await inner.public_export(thought["thought_id"]) is None


def test_inner_table_and_export_gate_are_allowlisted() -> None:
    """Static truth-boundary guard: only inner_life.py and the schema may
    reference inner_thoughts; only inner_life.py may call public_export.
    The prompt assembly layers are thereby covered by construction."""
    repo_root = Path(__file__).resolve().parents[1]
    for py_file in (repo_root / "core" / "src").rglob("*.py"):
        rel = py_file.relative_to(repo_root).as_posix()
        source = py_file.read_text(encoding="utf-8")
        if rel not in INNER_TABLE_ALLOWLIST:
            assert "inner_thoughts" not in source, f"{rel} reads inner_thoughts"
        if rel not in EXPORT_ALLOWLIST:
            assert "public_export" not in source, f"{rel} exports inner content"
