"""把她当成一个真实的人来设计：界面上关于她的话，用她自己的说法（2026-10-20）。

The rule this file pins: **every sentence the interface says ABOUT her is either
her own sentence or a fact the system reports** -- never the system talking about
itself in her place.

What was wrong, read off the surfaces on 2026-10-20:

  * Core already writes her own tendency lines -- 「她最近很想和人交流」
    (sora.presence.needs_vocab.NEED_LINES) -- and ships them inside the life
    snapshot (needs.significant_lines). The life card received them and threw
    them away, printing the band behind them instead: 「她近期在意：连接偏高」.
    Her own sentence was already in the shell's hands; the user saw a score.
  * The day record is her own work, but it was written in the third person
    (「把「X」往前推了一步」) under a heading that says 「她今天」.
  * The initiatives panel explained Core's machinery to the user (「提议由 Core
    的闸门决定何时出现：安静时段、冷却和每日预算…」) and printed raw gate codes
    (「quiet_hours」).
  * The reflection queue called itself 「待确认的观察」 and 「凭 N 条来源」.

What is pinned here (statically, plus two Core facts):

  1. the life card renders the significant_lines and prints no band;
  2. no surface explains Core's machinery or prints a raw gate code;
  3. every gate reason Core can emit has a Chinese sentence in the shell
     (cross-checked against sora.application.life.INITIATIVE_REASONS);
  4. every need signal has a person sentence for BOTH bands, so the card never
     has to fall back to a label;
  5. the day row is written in her voice (first person);
  6. the persona slots she reads are written to her, not named after the store.

The wording checks look at the TEMPLATE block only: a word inside a comment is
a note to the next developer, not a sentence the user reads. The one exception
is the composable, where the sentence table itself lives in code.

No Provider runs here.
"""

from __future__ import annotations

import pathlib

from sora.application.life import INITIATIVE_REASONS
from sora.presence.needs_vocab import NEED_IDS, NEED_LINES

REPO = pathlib.Path(__file__).resolve().parents[1]
SHELL = REPO / "shell" / "src"
LIFE_CARD = SHELL / "components" / "CompanionLifeCard.vue"
RECENT_CARD = SHELL / "components" / "RecentActivityCard.vue"
INITIATIVES = SHELL / "components" / "InitiativesPanel.vue"
REFLECTION = SHELL / "components" / "ReflectionReview.vue"
COMPOSABLE = SHELL / "composables" / "useCompanion.ts"
EXECUTION = REPO / "core" / "src" / "sora" / "application" / "activity_execution.py"
PERSONA = REPO / "core" / "src" / "sora" / "persona" / "assembly.py"


def _template(path: pathlib.Path) -> str:
    """The part of a .vue file the user actually reads."""
    text = path.read_text(encoding="utf-8")
    start = text.find("<template>")
    end = text.find("</template>")
    assert start != -1 and end != -1, f"{path.name} has no template block"
    return text[start:end]


def test_the_life_card_shows_her_sentence_instead_of_a_band() -> None:
    """Her sentence was already in the payload; the card must show it."""
    card = LIFE_CARD.read_text(encoding="utf-8")
    assert "significant_lines" in card, (
        "the card must read the sentences Core already sends"
    )
    assert "significantLines" in card
    shown = _template(LIFE_CARD)
    assert "level_band" not in shown, (
        "the band is a score; the surface shows her sentence instead"
    )
    assert "偏高" not in shown and "偏低" not in shown
    assert "她近期在意：" not in shown


def test_no_surface_explains_core_machinery_to_the_user() -> None:
    """The user is not the operator of Core's gates."""
    for path, banned in (
        (INITIATIVES, ("闸门", "冷却", "每日预算", "Core 的")),
        (RECENT_CARD, ("最近一步", "她的下一步")),
        (REFLECTION, ("待确认的观察", "条来源")),
        (LIFE_CARD, ("她近期在意",)),
    ):
        shown = _template(path)
        for word in banned:
            assert word not in shown, f"{path.name} still says {word}"


def test_no_surface_prints_a_raw_gate_code() -> None:
    """A code in the user's face is the system talking about itself."""
    panel = _template(INITIATIVES)
    assert "initiativeReasonText(" in panel, (
        "the verdict must go through the shell's sentence table"
    )
    assert "{{ verdicts[candidate.candidate_id].reason }}" not in panel, (
        "the raw code must not be interpolated straight into the page"
    )
    assert "step.reason_code" not in _template(INITIATIVES) and (
        "step.reason_code" not in INITIATIVES.read_text(encoding="utf-8")
    ), "a raw reason code must not reach the user"


def test_every_gate_reason_has_a_sentence_in_the_shell() -> None:
    """Core owns the closed set; the shell owns the sentence -- both must exist."""
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "initiativeReasonText" in composable
    for reason in INITIATIVE_REASONS:
        assert f"{reason}:" in composable, f"no sentence for gate reason {reason}"


def test_every_need_has_a_person_sentence_in_both_bands() -> None:
    """So the card never falls back to a label like 「连接」."""
    for need_id in NEED_IDS:
        for band in ("high", "low"):
            line = NEED_LINES.get((need_id, band))
            assert line, f"no person sentence for {need_id}/{band}"
            assert line.startswith("她"), f"{need_id}/{band} is not in her voice: {line}"


def test_the_day_row_is_written_in_her_voice() -> None:
    """Her own work, written as her own sentence."""
    source = EXECUTION.read_text(encoding="utf-8")
    assert 'f"我把「{title}」往前推了一步：{content}"' in source
    assert "我把手上那件事往前推了一步" in source
    assert 'f"把「{title}」往前推了一步：{content}"' not in source, (
        "the third-person form is the status report the user kept seeing"
    )


def test_the_persona_slots_are_written_to_her() -> None:
    """The prompt is where her voice is assembled; the store's vocabulary is not hers."""
    source = PERSONA.read_text(encoding="utf-8")
    assert "你告诉过我的事：" in source
    assert "我们之间还没定下的：" in source
    assert "工作槽" not in source
