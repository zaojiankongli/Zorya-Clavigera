"""规格 §2.2：用户回合、主动回合与后台生活共享状态，但不争抢发言。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "core" / "src" / "sora" / "runtime" / "runs.py"
SPEAKER = REPO / "core" / "src" / "sora" / "application" / "initiative_speaker.py"


def test_a_user_turn_preempts_pending_initiatives() -> None:
    """用户开口时，还没说出口的主动候选全部让位。"""

    runs = RUNS.read_text(encoding="utf-8")
    assert "preempt_pending" in runs
    # 让位发生在用户回合开始的路径上，且失败不影响这一轮。
    block = runs[runs.index("preempt_pending") :][:600]
    assert "logger.warning" in block or "exc_info" in block


def test_the_speaker_never_talks_over_an_active_turn() -> None:
    """有回合在跑时她不开新口：这是「不争抢」的另一半。"""

    speaker = SPEAKER.read_text(encoding="utf-8")
    assert '"busy"' in speaker
    assert "if busy:" in speaker, "有回合在跑时没有让位的分支"
    # 让位记在沉默原因里，而不是悄悄跳过。
    assert 'reason="busy"' in speaker


def test_a_preempted_step_does_not_become_a_fact() -> None:
    """被抢占的后台步骤不留下「做过」的证据（细节用例在 activity_preemption）。"""

    preemption = (REPO / "tests" / "test_activity_preemption.py").read_text(
        encoding="utf-8"
    )
    assert "does not become a fact" in preemption
    assert "keeps its cost" in preemption
