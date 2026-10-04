"""可引用来源的读法：`evidence.recent`（11.5 B4 的来源链前提）。

`project.step.execute` 要求 companion 的一步自带来源证据，但直到今天协议里没有任何地方
能拿到一条**真实存在**的证据 id：壳只能回读 `next_step.source_evidence_id`，而写下一步的
唯一生产入口（`project.next_step.set`）由壳发出、壳自己也没有来源可填——于是
「让她做一步」在真实使用里不可达，唯一跑通它的 `life-project.e2e.mjs` 用的是自造字符串。

这条命令是那条链的前提。两个语义由用例钉住：

- 被遗忘的证据**不再可引用**。原始台账保留行是为了管理，不是为了当新工作的地基；
  否则用户可以一边删掉一条来源，一边让下一步继续引用它。
- 必须带 `conversation_id`。不带范围的"最近的证据"是对整张台账排序，
  而选择器的语境就是眼前这段对话——同时也是 `idx_evidence_conversation` 能命中的形状。
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from starlette.testclient import TestClient

from sora.cognition.lifecycle import forget_assertion
from sora.cognition.store import CognitionStore
from sora.ipc import CoreContext, create_ipc_app
from sora.store import apply_migrations, create_engine, dispose_engine

TOKEN = "evidence-recent-token"
pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "evidence.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


def _call(client: TestClient, type_: str, payload: dict) -> dict:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "id": str(uuid4()),
                "revision": 0,
                "type": "auth",
                "payload": {"token": TOKEN},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {"v": 1, "id": str(uuid4()), "revision": 0, "type": type_, "payload": payload}
        )
        return ws.receive_json()


def _client(engine, cognition) -> TestClient:
    async def health() -> bool:
        return True

    return TestClient(
        create_ipc_app(
            CoreContext(
                token=TOKEN,
                data_dir=str(Path(engine.url.database or ".")),
                health_fn=health,
                cognition=cognition,
            )
        )
    )


async def test_lists_only_that_conversation_newest_first(engine) -> None:
    cog = CognitionStore(engine)
    first = await cog.append_evidence(content="第一段", source="user", conversation_id="A")
    await cog.append_evidence(content="别处的", source="user", conversation_id="B")
    last = await cog.append_evidence(content="最后一段", source="user", conversation_id="A")

    items = await cog.recent_citable_evidence(conversation_id="A")
    ids = [item["evidence_id"] for item in items]
    assert set(ids) == {first, last}
    assert ids[0] == last, "newest first"
    assert all(item["snippet"] for item in items)


async def test_forgotten_evidence_is_no_longer_citable(engine) -> None:
    """删掉的来源不能继续当地基：墓碑必须把它从可引用清单里拿掉。"""

    cog = CognitionStore(engine)
    doomed = await cog.append_evidence(content="要忘掉的", source="user", conversation_id="A")
    keep = await cog.append_evidence(content="留下的", source="user", conversation_id="A")
    assertion = await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=doomed
    )

    before = {
        item["evidence_id"] for item in await cog.recent_citable_evidence(conversation_id="A")
    }
    assert {doomed, keep} <= before

    assert await forget_assertion(engine, assertion.id, "evidence-recent-forget") is True
    after = {item["evidence_id"] for item in await cog.recent_citable_evidence(conversation_id="A")}
    assert doomed not in after, "被遗忘的证据仍可被引用"
    assert keep in after, "未涉及的证据不该被牵连"


async def test_command_is_reachable_and_requires_a_scope(engine) -> None:
    cog = CognitionStore(engine)
    await cog.append_evidence(content="可引用的一条", source="user", conversation_id="A")
    client = _client(engine, cog)

    answer = _call(client, "evidence.recent", {"conversation_id": "A"})
    assert answer["type"] == "evidence.recent", answer
    items = answer["payload"]["items"]
    assert len(items) == 1
    assert items[0]["snippet"] == "可引用的一条"

    unscoped = _call(client, "evidence.recent", {})
    assert unscoped["type"] == "error", unscoped

    without_cognition = _client(engine, None)
    missing = _call(without_cognition, "evidence.recent", {"conversation_id": "A"})
    assert missing["type"] == "error", missing
