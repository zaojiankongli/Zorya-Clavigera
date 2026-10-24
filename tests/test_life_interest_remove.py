"""兴趣可以删掉（P-170）。

P-156 只做了「加」：卡片能记下一个兴趣，却**永远删不掉**——一个打错的标签会一直挂在她卡上。
删是**破坏性**的（那是她记住的喜好），所以这一片给两件事：

- **两段式确认**：第一次点「×」只是进入「确定删？」，第二次才发命令
  （与异常 chips、身份回退同一形状）；
- **删没删到要如实回答**：store 返回 `rowcount > 0`，handler 回 `removed: true/false`，
  界面把 false 说成「这一条已经不在她的兴趣里了。」——**不假装成功**。

本文件钉住：

- store：删一条 → 列表里没有，**再删返回 False**（不是异常也不是 True）；空 id 被拒；
- handler：真删到 → `removed: true` 且回 `life.state`；id 不存在 → `removed: false`
  （仍是正常回复）；
- 命令进 `CommandType` 且进了 `HANDLERS` 表（`test_ipc_dispatch` 的那条规矩）；
- 壳：两段式、`data-testid` 带 id、`removed === false` 有对应的人话。
"""

from __future__ import annotations

import pytest

from sora.ipc.handlers.life import life_interest_remove
from sora.presence.companion_life import CompanionLifeStore
from sora.protocol.messages import CommandType, Envelope
from sora.store.db import create_engine


class _Life:
    def __init__(self, store: CompanionLifeStore) -> None:
        self.store = store
        self.removed: list[str] = []

    async def status(self, _now):
        return {"interests": []}

    async def remove_interest(self, interest_id: str) -> bool:
        self.removed.append(interest_id)
        return interest_id != "missing"


def _envelope(payload: dict) -> Envelope:
    return Envelope(type=CommandType.LIFE_INTEREST_REMOVE.value, payload=payload)


async def test_the_store_deletes_and_reports_whether_it_did(tmp_path) -> None:
    engine = await create_engine(tmp_path / "life.db")
    store = CompanionLifeStore(engine)
    created = await store.add_interest(label="手冲咖啡", kind="taste")
    assert await store.remove_interest(created["id"]) is True
    labels = [row["label"] for row in await store.list_interests()]
    assert "手冲咖啡" not in labels
    assert await store.remove_interest(created["id"]) is False


async def test_an_empty_id_is_refused(tmp_path) -> None:
    engine = await create_engine(tmp_path / "life.db")
    store = CompanionLifeStore(engine)
    with pytest.raises(ValueError):
        await store.remove_interest("   ")


async def test_the_handler_says_which_happened() -> None:
    class _Ctx:
        companion_life = _Life(CompanionLifeStore(None))  # type: ignore[arg-type]

    removed = await life_interest_remove(_Ctx(), _envelope({"id": "abc"}))
    assert removed.type == "life.state"
    assert removed.payload["removed"] is True
    missing = await life_interest_remove(_Ctx(), _envelope({"id": "missing"}))
    assert missing.payload["removed"] is False


def test_the_command_is_declared_and_dispatched() -> None:
    from sora.ipc.handlers.life import HANDLERS

    assert CommandType.LIFE_INTEREST_REMOVE.value == "life.interest.remove"
    assert HANDLERS[CommandType.LIFE_INTEREST_REMOVE] is life_interest_remove


def test_the_card_asks_twice_and_reports_the_miss() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    card = (root / "shell" / "src" / "components" / "CompanionLifeCard.vue").read_text(
        encoding="utf-8"
    )
    assert '"life.interest.remove"' in card
    assert 'data-testid="life-interest-trim"' in card
    assert "removingInterestId.value !== id" in card, "first click must only arm the confirm"
    assert "这一条已经不在她的兴趣里了。" in card