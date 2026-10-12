"""History view compaction (H3): the model-facing window is bounded.

What must hold (spec: context-compaction-20261012.md §2):

1. Short sessions pass through unchanged -- the compatibility anchor.
2. Under overflow the head (first meetings) and tail (recent turns) stay
   verbatim; the middle is squeezed, then dropped oldest-first.
3. The view estimate never exceeds the bound once the middle can pay for it;
   with an oversized protected head+tail the protection wins over the bound
   (never drop first meetings).
4. Whole-message drops leave exactly one gap placeholder.
5. The controller's real turn routes history through the view (assembly pin).
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.conversation import ConversationStore, RunStatus
from sora.ports.model import ModelChunk
from sora.runtime.context import estimate_token_cost
from sora.runtime.history_view import build_history_view
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@dataclass(slots=True)
class _Row:
    id: str
    role: str
    content: str


def _rows(*contents: str, role: str = "user") -> list[_Row]:
    return [
        _Row(id=f"m{i}", role=role if i % 2 == 0 else "assistant", content=c)
        for i, c in enumerate(contents)
    ]


def test_short_history_passes_through_unchanged() -> None:
    rows = _rows("你好", "你好呀，很高兴认识你。", "今天过得怎么样？")
    view = build_history_view(rows, max_history_tokens=2_000)
    assert [m["content"] for m in view.messages] == [r.content for r in rows]
    assert view.original_count == 3
    assert view.truncated_messages == 0
    assert view.dropped_messages == 0
    assert view.head_ids == ("m0", "m1")


def test_head_and_tail_survive_verbatim_under_overflow() -> None:
    head_first = "初次见面：我叫早空。"
    tail_last = "刚刚说的那件事我们继续。"
    middle = [f"第{i}轮中间内容" + "细节" * 400 for i in range(20)]
    rows = _rows(head_first, *middle, tail_last)
    # Middle entries are ~800 chars; force Phase A with an explicit cap so
    # the squeeze mark is exercised, with a bound that still fits head 2 +
    # tail 8 verbatim plus the squeezed middle.
    view = build_history_view(rows, max_history_tokens=4_000, per_message_cap=400)
    contents = [m["content"] for m in view.messages]
    assert contents[0] == head_first
    assert contents[-1] == tail_last
    assert view.kept_head == 2
    assert view.kept_tail == 8
    assert view.estimated_tokens <= 4_000
    # The squeezed middle carries the honest-degradation mark, not silence.
    squeezed = [c for c in contents if c.endswith("…[早前内容已压缩]")]
    assert squeezed, "overflow must squeeze middle messages with a mark"
    assert view.truncated_messages >= 1


def test_bound_is_absolute_even_with_long_protected_messages() -> None:
    # Protection is an ordering preference; the bound wins. The protected
    # tail yields oldest-first, then the head (first message last), and the
    # newest message always survives.
    rows = _rows(*[f"第{i}条：" + "长" * 3000 for i in range(12)])
    view = build_history_view(rows, max_history_tokens=1_200)
    assert view.estimated_tokens <= 1_200
    contents = [m["content"] for m in view.messages]
    assert contents[-1].startswith("第11条")
    assert view.dropped_messages >= 1


def test_middle_squeezed_to_cap_with_marker() -> None:
    long_middle = "长" * 3_000
    rows = _rows("头", long_middle, "尾")
    view = build_history_view(rows, max_history_tokens=400, head_keep=1, tail_keep=1)
    squeezed = view.messages[1]["content"]
    assert squeezed.startswith("长" * 1_200)
    assert squeezed.endswith("…[早前内容已压缩]")


def test_drops_oldest_first_until_bounded() -> None:
    rows = _rows(*[f"消息{i}：" + "字" * 200 for i in range(30)])
    view = build_history_view(rows, max_history_tokens=600)
    contents = [m["content"] for m in view.messages]
    # The bound is absolute (unless a single squeezed message cannot fit).
    assert view.estimated_tokens <= 600
    # Oldest messages died first: what survives of the numbered sequence keeps
    # increasing, and the head zone (first 2) survived as the leading entries.
    numbered = [c for c in contents if c.startswith("消息")]
    indexes = [int(c.split("：")[0].removeprefix("消息")) for c in numbered]
    assert indexes == sorted(indexes)
    assert indexes[0] == 0
    assert view.head_ids == ("m0", "m1")
    assert indexes[-1] == 29


def test_gap_placeholder_appears_once_when_messages_dropped() -> None:
    rows = _rows(*[f"消息{i}：" + "字" * 300 for i in range(40)])
    view = build_history_view(rows, max_history_tokens=500)
    placeholders = [m for m in view.messages if m["content"] == "[此前的部分早期对话未展示]"]
    assert view.dropped_messages >= 1
    assert len(placeholders) == 1


def test_boundedness_invariant_randomized() -> None:
    rng = random.Random(20261012)
    for _ in range(50):
        n = rng.randint(0, 60)
        rows = _rows(*[
            rng.choice(["短", "中等长度" * rng.randint(1, 60), "很长" * rng.randint(1, 600)])
            for _ in range(n)
        ])
        bound = rng.randint(100, 1500)
        view = build_history_view(rows, max_history_tokens=bound)
        total = sum(estimate_token_cost(m["content"]) for m in view.messages)
        # The bound is absolute: the view estimate never exceeds it, no
        # matter how pathological the input mix is.
        assert total <= bound, f"view {total} exceeded bound {bound}"
        if n:
            # The newest message always survives (possibly squeezed, but
            # never dropped or absent); the first meeting survives unless
            # the bound is so small that even a marker-only line cannot fit
            # alongside it.
            assert view.messages[-1]["content"].startswith(rows[-1].content[:4]) or (
                view.messages[-1]["content"].endswith("早前内容已压缩]")
            )
            first = view.messages[0]["content"]
            assert first.startswith(rows[0].content[:4]) or first.endswith(
                "早前内容已压缩]"
            ) or first.startswith("[此前")


def test_rejects_invalid_bounds() -> None:
    import pytest

    with pytest.raises(ValueError):
        build_history_view([], max_history_tokens=0)
    with pytest.raises(ValueError):
        build_history_view([], max_history_tokens=100, per_message_cap=0)


# ---- assembly pin: the real turn routes history through the view ----------


class CapturingModel:
    profile_id = "test-capture"
    supports_tools = False
    received_history: list[dict] | None = None

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        type(self).received_history = list(history)
        yield ModelChunk(text="好的。", done=False)
        yield ModelChunk(text="", done=True)


class _NoToolRuntime:
    async def propose(self, *, name, args, run_id):  # noqa: ANN001
        return {"requires_approval": False, "result": "ok"}


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "history-view.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _wait_terminal(store: ConversationStore, run_id: str) -> None:
    for _ in range(400):
        run = await store.get_run(run_id)
        if run is not None and run.status in {
            RunStatus.COMPLETE.value,
            RunStatus.CANCELLED.value,
            RunStatus.ERROR.value,
        }:
            return
        await asyncio.sleep(0.005)
    raise TimeoutError("run did not finish")


async def test_run_controller_bounds_history_sent_to_model(engine: AsyncEngine) -> None:
    store = ConversationStore(engine)
    cid = await store.create_conversation()
    # Inject 30 long complete turns -- far over the 2000-token view bound.
    for i in range(30):
        await store.insert_message(
            conversation_id=cid, role="user", content=f"用户第{i}轮：" + "问题细节" * 300
        )
        await store.insert_message(
            conversation_id=cid,
            role="assistant",
            content=f"回复第{i}轮：" + "回答细节" * 300,
        )
    controller = RunController(
        store,
        CapturingModel(),
        emit=lambda *_a, **_k: asyncio.sleep(0),
        tools=_NoToolRuntime(),
    )
    result = await controller.send(conversation_id=cid, text="新的一轮")
    await _wait_terminal(store, result["run_id"])
    received = CapturingModel.received_history
    assert received is not None
    total = sum(estimate_token_cost(m["content"]) for m in received)
    assert total <= RunController._HISTORY_VIEW_MAX_TOKENS
    # The oldest rows inside the model's 40-row window lead the view
    # verbatim. The window excludes the current turn's own rows; with 60
    # injected rows the window opens at "回复第10轮" (row 21), and head
    # protection keeps it whole (est 1816 < 2000 -- nothing left to squeeze).
    assert received[0]["role"] == "assistant"
    assert received[0]["content"].startswith("回复第10轮")
    assert len(received[0]["content"]) == len("回复第10轮：") + len("回答细节") * 300
    # The SQLite rows were never touched: the full text is still readable.
    window = await store.history(cid, limit=100)
    assert any(m.content == "用户第29轮：" + "问题细节" * 300 for m in window)
