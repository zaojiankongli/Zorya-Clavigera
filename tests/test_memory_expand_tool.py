# 链式召回（super-agent borrowings §Inline & Spill）：模型按 ID 展开记忆。
# 上下文只内联短引文与 assertion:{id}，完整内容、出处与修正链通过
# memory_expand 工具逐跳读取；单次一个 ID，超长证据截断并带显式标记。

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.conversation import ConversationStore
from sora.capability.tools import ToolRuntime, build_default_registry
from sora.cognition.store import CognitionStore
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def store(engine: AsyncEngine):
    cs = ConversationStore(engine)
    await cs.ensure_schema()
    return cs


@pytest.fixture
def events():
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    return out, emit


@pytest_asyncio.fixture
async def cog(engine: AsyncEngine) -> CognitionStore:
    return CognitionStore(engine)


async def _seed_revision_chain(cog: CognitionStore) -> dict[str, str]:
    """单值谓词的两代事实：旧「上海」被新「北京」取代（多值谓词并存，无取代链）。"""
    ev_old = await cog.append_evidence(
        content="我住在上海", source="test", occurred_at="2024-03-01T09:00:00+00:00"
    )
    old = await cog.upsert_assertion(
        subject="user", predicate="lives_in", object="上海",
        source_evidence_id=str(ev_old), confidence=1.0,
    )
    ev_new = await cog.append_evidence(
        content="我搬到北京了", source="test", occurred_at="2026-06-01T09:00:00+00:00"
    )
    new = await cog.upsert_assertion(
        subject="user", predicate="lives_in", object="北京",
        source_evidence_id=str(ev_new), confidence=1.0,
    )
    assert old is not None and new is not None
    return {"old": old.id, "new": new.id}


async def test_expand_returns_sources_and_previous_versions(
    cog: CognitionStore, store: ConversationStore, events, tmp_path: Path
) -> None:
    out, emit = events
    ids = await _seed_revision_chain(cog)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, memory=cog)
    result = await tools.propose(name="memory_expand", args={"fact_id": ids["new"]})
    assert result["state"] == "succeeded"
    payload = result["result"]["result"]
    assert payload["found"] is True
    assert payload["assertion"]["object"] == "北京"
    assert payload["epistemic_kind"] == "user_statement"
    assert [s["content"] for s in payload["sources"]] == ["我搬到北京了"]
    assert payload["sources"][0]["content_truncated"] is False
    assert payload["previous_versions"] and payload["previous_versions"][0]["id"] == ids["old"]

    # 逐跳：沿修正链读旧一代，能看到取代它的那一代的 id
    old = await tools.propose(name="memory_expand", args={"fact_id": ids["old"]})
    assert old["state"] == "succeeded"
    old_payload = old["result"]["result"]
    assert old_payload["found"] is True
    assert old_payload["assertion"]["object"] == "上海"
    assert old_payload["assertion"]["superseded_by"] == ids["new"]
    assert [s["content"] for s in old_payload["sources"]] == ["我住在上海"]


async def test_expand_accepts_assertion_prefixed_id(
    cog: CognitionStore, store: ConversationStore, events, tmp_path: Path
) -> None:
    out, emit = events
    ids = await _seed_revision_chain(cog)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, memory=cog)
    bare = await tools.propose(name="memory_expand", args={"fact_id": ids["new"]})
    prefixed = await tools.propose(
        name="memory_expand", args={"fact_id": "assertion:" + ids["new"]}
    )
    assert prefixed["state"] == "succeeded"
    assert prefixed["result"]["result"] == bare["result"]["result"]


async def test_expand_unknown_id_reports_found_false(
    cog: CognitionStore, store: ConversationStore, events, tmp_path: Path
) -> None:
    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path, memory=cog)
    result = await tools.propose(
        name="memory_expand", args={"fact_id": "assertion:00000000-0000-0000-0000-000000000000"}
    )
    assert result["state"] == "succeeded"
    assert result["result"]["result"] == {
        "found": False,
        "fact_id": "00000000-0000-0000-0000-000000000000",
    }


async def test_expand_truncates_long_evidence_with_explicit_flag(
    cog: CognitionStore, store: ConversationStore, events, tmp_path: Path
) -> None:
    out, emit = events
    long_text = "她说过很长的一段话：" + "细节" * 300
    ev = await cog.append_evidence(content=long_text, source="test")
    fact = await cog.upsert_assertion(
        subject="user", predicate="prefers", object="安静的环境",
        source_evidence_id=str(ev), confidence=1.0,
    )
    assert fact is not None
    tools = ToolRuntime(store, emit, data_dir=tmp_path, memory=cog)
    result = await tools.propose(name="memory_expand", args={"fact_id": fact.id})
    source = result["result"]["result"]["sources"][0]
    assert source["content_truncated"] is True
    assert len(source["content"]) == 400


async def test_expand_without_wired_memory_fails_loudly(
    store: ConversationStore, events, tmp_path: Path
) -> None:
    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path)
    result = await tools.propose(name="memory_expand", args={"fact_id": "assertion:x1"})
    assert result["state"] == "failed"
    assert "memory read is not wired" in result["result"]["error"]


async def test_expand_requires_fact_id(
    cog: CognitionStore, store: ConversationStore, events, tmp_path: Path
) -> None:
    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path, memory=cog)
    result = await tools.propose(name="memory_expand", args={})
    assert result["state"] == "failed"
    assert "fact_id" in result["result"]["error"]


def test_expand_is_visible_in_core_toolset() -> None:
    registry = build_default_registry()
    assert "memory_expand" in registry.visible_names(toolsets=("core",))
    spec = registry.get("memory_expand")
    assert spec is not None
    assert spec.risk == "low"
    assert spec.requires_approval is False
    defs = registry.openai_tool_defs()
    entry = next(d for d in defs if d["function"]["name"] == "memory_expand")
    # 两个入口参数二选一，都可选：必填校验由 handler 的 exactly-one 门负责
    assert entry["function"]["parameters"].get("required") is None


async def test_expand_by_query_returns_full_records(
    cog: CognitionStore, store: ConversationStore, events, tmp_path: Path
) -> None:
    out, emit = events
    ids = await _seed_revision_chain(cog)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, memory=cog)
    result = await tools.propose(name="memory_expand", args={"query": "北京"})
    assert result["state"] == "succeeded"
    payload = result["result"]["result"]
    assert payload["found"] is True
    assert payload["query"] == "北京"
    top = payload["results"][0]
    assert top["found"] is True
    assert top["assertion"]["object"] == "北京"
    assert [s["content"] for s in top["sources"]] == ["我搬到北京了"]
    # 发现结果携带 id：修正链里的旧代可以用 fact_id 继续逐跳
    assert top["assertion"]["id"] == ids["new"]
    assert top["previous_versions"] and top["previous_versions"][0]["id"] == ids["old"]
    hop = await tools.propose(
        name="memory_expand", args={"fact_id": top["previous_versions"][0]["id"]}
    )
    assert hop["state"] == "succeeded"
    assert hop["result"]["result"]["assertion"]["object"] == "上海"


async def test_expand_query_with_no_matches_reports_found_false(
    cog: CognitionStore, store: ConversationStore, events, tmp_path: Path
) -> None:
    out, emit = events
    await _seed_revision_chain(cog)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, memory=cog)
    result = await tools.propose(name="memory_expand", args={"query": "不存在的话题"})
    assert result["state"] == "succeeded"
    assert result["result"]["result"] == {"found": False, "query": "不存在的话题"}


async def test_expand_rejects_ambiguous_or_empty_arguments(
    cog: CognitionStore, store: ConversationStore, events, tmp_path: Path
) -> None:
    out, emit = events
    ids = await _seed_revision_chain(cog)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, memory=cog)
    both = await tools.propose(
        name="memory_expand", args={"fact_id": ids["new"], "query": "北京"}
    )
    assert both["state"] == "failed"
    assert "exactly one" in both["result"]["error"]
    neither = await tools.propose(name="memory_expand", args={})
    assert neither["state"] == "failed"
    assert "exactly one" in neither["result"]["error"]


class _StubModel:
    """按脚本逐轮回放：第一轮调用 memory_expand，第二轮收尾。"""

    profile_id = "openai-compatible-default"
    supports_tools = True

    def __init__(self, rounds: list[list[ModelChunk]]) -> None:
        self._rounds = list(rounds)
        self.calls: list[dict[str, Any]] = []

    async def stream(
        self,
        *,
        system: str,
        history: list[dict[str, Any]],
        user_text: str,
        tools: list[dict[str, Any]] | None = None,
    ):
        self.calls.append(
            {"system": system, "history": list(history), "user_text": user_text, "tools": tools}
        )
        for chunk in self._rounds.pop(0):
            yield chunk


async def test_run_loop_feeds_expansion_back_to_model(
    cog: CognitionStore,
    store: ConversationStore,
    events,
    tmp_path: Path,
) -> None:
    out, emit = events
    ids = await _seed_revision_chain(cog)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, memory=cog)
    model = _StubModel(
        [
            [
                ModelChunk(
                    text="",
                    tool_call={
                        "id": "call_1",
                        "name": "memory_expand",
                        "arguments": {"fact_id": "assertion:" + ids["old"]},
                    },
                ),
            ],
            [ModelChunk(text="你以前住在上海，现在住在北京。", done=True)],
        ]
    )
    runs = RunController(store, model, emit=emit, tools=tools)
    started = await runs.send(conversation_id=None, text="我之前说自己住在哪来着")
    await runs._active[started["run_id"]].task

    assert model.calls[0]["tools"] is not None
    tool_names = [d["function"]["name"] for d in model.calls[0]["tools"]]
    assert "memory_expand" in tool_names
    continuation = json.dumps(model.calls[1]["history"], ensure_ascii=False)
    assert "我住在上海" in continuation
    assert ids["new"] in continuation
    types = [t for t, _ in out]
    assert "tool.result" in types
    assert out[-1][0] == "conversation.message"
    assert out[-1][1]["status"] == "complete"
