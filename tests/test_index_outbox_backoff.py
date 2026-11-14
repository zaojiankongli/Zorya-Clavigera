"""索引 outbox 的退避与失败读数（Super-agent Effects 借题）。

`index_outbox` 从 0008 起就有 `attempts` / `last_error` 两列，但两列只在
INSERT 时被写过一次。嵌入失败的行留在 `pending`，`attempts` 永远是 0，
下一回合立刻重试同一个失败——一个挂掉的网关会让每一回合都花一次网络往返，
而外部看不到任何「它已经失败很多次了」的读数。

这片把两列变成真的：失败一次 attempts+1 并记 `last_error`，重试前先等
`RETRY_BASE_SECONDS * 2**(attempts-1)`（上限 `RETRY_CEILING_SECONDS`）；
成功写回时 attempts 归零、last_error 清空。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.cognition.indexing import (
    RETRY_BASE_SECONDS,
    RETRY_CEILING_SECONDS,
    EmbeddingIndexStore,
)
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


class _DeadEmbedding:
    """Provider down: every call fails."""

    async def embed(self, _text: str) -> list[float]:
        raise RuntimeError("embedding gateway down")

    async def embed_many(self, _texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedding gateway down")


class _AliveEmbedding:
    def __init__(self) -> None:
        self.calls = 0

    async def embed(self, _text: str) -> list[float]:
        self.calls += 1
        return [0.1, 0.2]

    async def embed_many(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        return [[0.1, 0.2] for _ in texts]


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "backoff.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine):
    return CognitionStore(engine)


async def _seed(engine, cog, embedding) -> tuple[EmbeddingIndexStore, str]:
    from sora.config import PROVIDER_STATUS

    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedding)
    await idx.ensure_space()
    ev = await cog.append_evidence(content="user:likes=茶", source="test")
    assertion = await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=ev
    )
    assert assertion is not None
    await idx.enqueue_upsert(
        space_id="assertions-v1",
        target_type="assertion",
        target_id=assertion.id,
        vector=None,
    )
    PROVIDER_STATUS["embedding"] = "configured"
    return idx, assertion.id


async def _outbox_row(engine) -> dict:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT state, attempts, last_error, updated_at FROM index_outbox "
                    "ORDER BY created_at DESC LIMIT 1"
                )
            )
        ).mappings().first()
    return dict(row)


async def test_a_failed_embedding_counts_an_attempt(engine, cog) -> None:
    from sora.config import PROVIDER_STATUS

    idx, _ = await _seed(engine, cog, _DeadEmbedding())
    try:
        first = await idx.drain_outbox()
        row = await _outbox_row(engine)
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    assert first["processed"] == 0
    assert first["failed"] >= 1
    assert row["state"] == "pending", "失败不能把行丢掉：它还要重试"
    assert row["attempts"] == 1
    assert row["last_error"] == "embedding_unavailable"


async def test_the_second_drain_inside_the_window_does_not_retry(engine, cog) -> None:
    """退避窗口内不再重试：不会每一回合都撞一次网络。"""

    from sora.config import PROVIDER_STATUS

    embedding = _DeadEmbedding()
    idx, _ = await _seed(engine, cog, embedding)
    try:
        await idx.drain_outbox()
        # 立刻再跑一次：行还在退避窗口里，什么都不该被选中。
        second = await idx.drain_outbox()
        row = await _outbox_row(engine)
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    assert second["processed"] == 0
    assert second["failed"] == 0, "窗口内根本没有尝试，不该再记一次失败"
    assert row["attempts"] == 1


async def test_the_window_grows_and_stops_at_the_ceiling(engine, cog) -> None:
    """attempts 增长时窗口按 2 的幂增长，并在上限处停止。"""

    from sora.config import PROVIDER_STATUS

    idx, _ = await _seed(engine, cog, _DeadEmbedding())
    try:
        # 第一次失败：attempts=1，窗口 BASE。
        await idx.drain_outbox()
        assert (await _outbox_row(engine))["attempts"] == 1

        # 把上次尝试时间拨到刚好越过第一个窗口，第二次尝试应当被选中。
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE index_outbox SET updated_at = :ts"),
                {
                    "ts": (
                        datetime.now(UTC) - timedelta(seconds=RETRY_BASE_SECONDS + 1)
                    ).isoformat()
                },
            )
        await idx.drain_outbox()
        row = await _outbox_row(engine)
        assert row["attempts"] == 2

        # 第二次失败后的窗口是 BASE 的两倍：只过了 BASE 时仍不该重试。
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE index_outbox SET updated_at = :ts"),
                {
                    "ts": (
                        datetime.now(UTC) - timedelta(seconds=RETRY_BASE_SECONDS)
                    ).isoformat()
                },
            )
        skipped = await idx.drain_outbox()
        assert skipped["processed"] == 0
        assert (await _outbox_row(engine))["attempts"] == 2

        # 拨到上限之外，仍然会被选中：上限之后不再继续放大。
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE index_outbox SET attempts = 20, updated_at = :ts"),
                {
                    "ts": (
                        datetime.now(UTC) - timedelta(seconds=RETRY_CEILING_SECONDS + 5)
                    ).isoformat()
                },
            )
        await idx.drain_outbox()
        assert (await _outbox_row(engine))["attempts"] == 21
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"


async def test_a_successful_embedding_clears_the_failure_record(engine, cog) -> None:
    from sora.config import PROVIDER_STATUS

    idx, _ = await _seed(engine, cog, _DeadEmbedding())
    try:
        await idx.drain_outbox()
        assert (await _outbox_row(engine))["attempts"] == 1

        alive = _AliveEmbedding()
        idx = EmbeddingIndexStore(engine, cognition=cog, embedding=alive)
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE index_outbox SET updated_at = '2000-01-01T00:00:00+00:00'")
            )
        result = await idx.drain_outbox()
        row = await _outbox_row(engine)
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    assert result["processed"] == 1
    assert row["state"] == "done"
    assert row["attempts"] == 0
    assert row["last_error"] is None


async def test_the_rebuild_drain_retries_inside_the_backoff_window(engine, cog) -> None:
    """追平路径忽略退避：重建只有 20 轮，窗口内的失败行必须再试一次。"""

    from sora.config import PROVIDER_STATUS

    embedding = _DeadEmbedding()
    idx, _ = await _seed(engine, cog, embedding)
    try:
        await idx.drain_outbox()
        assert (await _outbox_row(engine))["attempts"] == 1
        # 立刻以追平语义再跑：退避窗口还在，但重建没有下一个 30 秒。
        settle = await idx.drain_outbox(_ops=("upsert",), _ignore_backoff=True)
        row = await _outbox_row(engine)
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    assert settle["failed"] == 1, "窗口内的行被强制重试并再次失败"
    assert row["attempts"] == 2, "追平重试也记账，不是悄悄白跑"


async def test_stats_reports_what_is_retrying(engine, cog) -> None:
    """诊断读数：有几条在退避、退到第几次、最近一次的错误是什么。"""

    from sora.config import PROVIDER_STATUS

    idx, _ = await _seed(engine, cog, _DeadEmbedding())
    try:
        await idx.drain_outbox()
        stats = await idx.stats()
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    assert stats["pending_outbox"] == 1
    assert stats["retrying_outbox"] == 1
    assert stats["max_attempts"] == 1
    assert stats["last_outbox_error"] == "embedding_unavailable"
