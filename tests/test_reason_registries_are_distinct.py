"""两张「为什么」表是两个键空间，各有各的门（P-270）。

P-242 的边界里写过「与 `TRIGGER_REASONS` 是两套，没有共用同一份」——像是一处欠账。
这一片把它查清楚：它们**回答的不是同一个问题**，各自都有双向覆盖的门：

- `TRIGGER_REASONS`（`persona/initiatives.py`）：语料 trigger → 她为什么主动开口；
  由 `test_initiative_reason.py::test_every_corpus_trigger_has_one_reason_and_no_extras` 双向钉住。
- `CURIOSITY_REASONS`（`ipc/handlers/life.py`）：`derived:*` 规则 → 这个问题为什么被想到；
  由 `test_curiosity_reasons_cover_rules.py` 双向钉住。

所以「两套」是**设计**，不是缺陷；但**没有任何东西禁止有人把两边的键混用**。这一片加那道门。
"""

from __future__ import annotations

from sora.ipc.handlers.life import CURIOSITY_REASONS
from sora.persona.initiatives import TRIGGER_REASONS


def test_the_two_reason_tables_answer_different_questions() -> None:
    """A curiosity rule is not a corpus trigger: the key spaces must not overlap."""

    assert not (set(CURIOSITY_REASONS) & set(TRIGGER_REASONS))


def test_a_curiosity_reason_is_keyed_by_a_rule_id() -> None:
    assert all(key.startswith("derived:") for key in CURIOSITY_REASONS)


def test_no_reason_is_blank() -> None:
    """A registered sentence that says nothing is worse than a missing one."""

    blank = [k for k, v in CURIOSITY_REASONS.items() if not v.strip()]
    blank += [k for k, v in TRIGGER_REASONS.items() if not v.strip()]
    assert not blank, blank
