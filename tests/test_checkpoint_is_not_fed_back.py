"""规格 §4.2：被拒绝的草稿与超时截断的半成品可见，但不当作成品喂回模型。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EXECUTION = REPO / "core" / "src" / "sora" / "application" / "activity_execution.py"
CONTRIBUTORS = REPO / "core" / "src" / "sora" / "runtime" / "contributors.py"


def test_the_checkpoint_has_a_read_face_that_redacts_when_sources_are_gone() -> None:
    """看得到，但来源被删之后只剩种类。"""

    source = EXECUTION.read_text(encoding="utf-8")
    assert "async def _checkpoint_view" in source
    assert 'redacted": "source_invalidated' in source
    assert '"kind": str(kind)' in source


def test_a_checkpoint_never_enters_the_prompt() -> None:
    """提示词贡献者里没有任何读检查点的入口：半截稿不能当成她的作品。"""

    contributors = CONTRIBUTORS.read_text(encoding="utf-8")
    for word in ("checkpoint", "partial_output", "rejected_draft"):
        assert word not in contributors, (
            f"提示词贡献者里出现了检查点入口 {word!r}：半截稿会被当成成品"
        )


def test_a_checkpoint_is_bounded_and_fails_closed() -> None:
    """没有正文就没有检查点；超长按上限截断并标记。"""

    source = EXECUTION.read_text(encoding="utf-8")
    assert "STEP_CHECKPOINT_MAX_CHARS = 8000" in source
    assert "truncated=len(stripped) > STEP_CHECKPOINT_MAX_CHARS" in source
    assert "CHECKPOINT_KINDS = frozenset" in source
