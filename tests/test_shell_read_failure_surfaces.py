# 三处「读失败要说话」的接线各自钉住：删掉任何一段，界面又会安静地空一块。

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = ROOT / "shell" / "src" / "components"


def _read(name: str) -> str:
    return (COMPONENTS / name).read_text(encoding="utf-8")


def test_the_life_card_reports_a_failed_read() -> None:
    source = _read("CompanionLifeCard.vue")
    assert 'data-testid="life-card-error"' in source
    assert "loadError.value = errorSentence(cause)" in source


def test_the_recent_card_reports_both_failed_reads() -> None:
    source = _read("RecentActivityCard.vue")
    assert 'data-testid="recent-project-error"' in source
    assert 'data-testid="recent-steps-error"' in source
    assert "projectError.value = errorSentence(cause)" in source
    assert "if (props.stepsError) return \"她的进展没读出来\"" in source


def test_the_copresence_panel_reports_both_reads() -> None:
    source = _read("CoPresencePanel.vue")
    assert 'data-testid="joint-read-error"' in source
    assert 'data-testid="shared-read-error"' in source
    assert "jointReadError.value = errorSentence(cause)" in source
    assert "sharedReadError.value = errorSentence(cause)" in source
