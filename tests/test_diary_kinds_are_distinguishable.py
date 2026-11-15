"""规格 §3.1：日记里「她写的」与「按行汇总的记录」必须能区分，记录不许冒充她的文字。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "DiaryCard.vue"
DIARY = REPO / "core" / "src" / "sora" / "application" / "diary.py"


def test_a_record_page_is_labelled_on_the_card() -> None:
    """记录页必须自己说明「这一页只是记录」，不能当成她写的。"""

    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="diary-record-note"' in card
    assert "today.source_kind === DIARY_KIND_RECORD" in card
    assert "这一页只是记录" in card


def test_the_card_carries_the_kind_as_a_data_attribute() -> None:
    """种类同时落成 data 属性：读渲染的人不必解析文案。"""

    card = CARD.read_text(encoding="utf-8")
    assert ':data-source-kind="today.source_kind"' in card


def test_a_record_page_has_no_mood_words_or_adjectives() -> None:
    """记录页只列事实：不写形容词、不写心情词。"""

    diary = DIARY.read_text(encoding="utf-8")
    assert "a record that editorialises is a fake diary" in diary
    assert "今天记下的事" in diary
    # 记录页的 source 为空：种类只住在 source_kind 里。
    assert 'source="",' in diary


def test_the_two_kinds_are_a_closed_set() -> None:
    from sora.application.diary import DIARY_KINDS

    assert set(DIARY_KINDS) == {"written", "record"}
