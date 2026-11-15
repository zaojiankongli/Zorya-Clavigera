"""规格 §3.1：删除之后，暂停任务、附件与正在生成的内容都遵守同一失效规则。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "core" / "src" / "sora" / "runtime" / "runs.py"
LIFECYCLE = REPO / "core" / "src" / "sora" / "cognition" / "lifecycle.py"


def test_forgetting_cancels_every_running_turn_first() -> None:
    """删除发生在回合运行中：先把在跑的回合停掉，再翻证据。"""

    source = RUNS.read_text(encoding="utf-8")
    block = source[source.index("async def forget_memory") :][:900]
    assert "for run_id in list(self._active):" in block
    assert "await self.cancel(run_id)" in block
    # 取消发生在翻证据之前，顺序是这条纪律的一半。
    assert block.index("await self.cancel(run_id)") < block.index("forget_assertion")


def test_forgetting_revokes_pending_tool_proposals() -> None:
    """待批准的工具提案也不能在删除之后被兑现。"""

    source = RUNS.read_text(encoding="utf-8")
    block = source[source.index("async def forget_memory") :][:900]
    assert "memory_boundary" in block
    tools_source = (REPO / "core" / "src" / "sora" / "capability" / "tools.py").read_text(
        encoding="utf-8"
    )
    assert "memory_context_reset" in tools_source


def test_the_forget_transaction_clears_the_working_surfaces() -> None:
    """工作记忆、注意力、置信声明、检索轨迹都随删除清掉。"""

    source = LIFECYCLE.read_text(encoding="utf-8")
    for table in (
        "working_memory",
        "attention_focus",
        "confidence_claims",
        "memory_retrieval_traces",
    ):
        assert f"DELETE FROM {table}" in source, f"删除没有清掉 {table}"
    # 上下文边界抬一格：删除之前取到的历史不会在下一轮被重新取用。
    assert "revision = revision + 1, reset_at = :ts" in source
