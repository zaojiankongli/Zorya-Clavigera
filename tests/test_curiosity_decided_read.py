"""队列的另一半：她问过的、她先不问的（P-213）。

P-203 只把 `open` 那一半显示出来：**决定过的两类在界面上完全不存在**。
而它们恰恰是「这件事我和你说过」的记录——
只显示还在排队的，等于把对话的一半藏起来。

这一片让 `curiosity.list` 一并返回最近 10 条**已决定**的行
（`status` + `decided_at`），面板在「她想知道的事」下面列出：
**问过了** / **先不问** + 原话 + 时间。
"""

from __future__ import annotations

from sora.ipc.handlers.life import curiosity_decide, curiosity_list
from sora.presence.curiosity import CuriosityStore
from sora.protocol.messages import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


async def _store(tmp_path):
    engine = await create_engine(tmp_path / "curiosity.db")
    await apply_migrations(engine)
    store = CuriosityStore(engine)
    await store.ensure_schema()
    return store, engine


async def test_the_read_carries_the_decided_rows(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    asked = await store.add(text_="窗台的薄荷要不要换盆？", origin_kind="her")
    dropped = await store.add(text_="今天想不想出门？", origin_kind="her")
    assert await store.decide(asked["id"], ask=True) is not None
    assert await store.decide(dropped["id"], ask=False) is not None

    class _Ctx:
        curiosity = store

    reply = await curiosity_list(_Ctx(), Envelope(type="curiosity.list", payload={}))
    decided = reply.payload["decided"]
    assert len(decided) == 2
    statuses = {row["status"] for row in decided}
    assert statuses == {"asked", "dropped"}, "both decisions are part of the record"
    assert all(row["decided_at"] for row in decided)
    assert reply.payload["questions"] == [], "the open half is unchanged"
    await dispose_engine(engine)


async def test_the_decision_is_what_moves_it_across(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    row = await store.add(text_="要不要问问他周末的安排？", origin_kind="her")

    class _Ctx:
        curiosity = store

    before = await curiosity_list(_Ctx(), Envelope(type="curiosity.list", payload={}))
    assert before.payload["questions"] and not before.payload["decided"]

    await curiosity_decide(
        _Ctx(), Envelope(type="curiosity.decide", payload={"curiosity_id": row["id"], "ask": True})
    )
    after = await curiosity_list(_Ctx(), Envelope(type="curiosity.list", payload={}))
    assert after.payload["questions"] == []
    assert [item["id"] for item in after.payload["decided"]] == [row["id"]]
    await dispose_engine(engine)


def test_the_panel_lists_them_with_their_decision() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    panel = (root / "shell" / "src" / "components" / "SettingsPanel.vue").read_text(
        encoding="utf-8"
    )
    assert 'data-testid="curiosity-decided"' in panel
    assert 'data-testid="curiosity-decided-item"' in panel
    assert '"问过了"' in panel and '"先不问"' in panel