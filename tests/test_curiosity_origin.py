"""她说的事，要分得清是谁的主意（P-239）。

队列里既有**她想到的**，也有**你提的**。读面若不说这一点，一列问题就像同一个声音。
这一片把「谁的主意」交给 Core 决定一次（`origin`），面板只负责显示。
"""

from __future__ import annotations

from sora.ipc.handlers.life import _curiosity_origin


def test_a_question_the_person_added_is_theirs() -> None:
    assert _curiosity_origin({"source": "person"}) == "person"


def test_a_question_a_rule_derived_is_hers() -> None:
    assert _curiosity_origin({"source": "derived:goal_paused"}) == "her"
    assert _curiosity_origin({"source": "derived:ritual_missed"}) == "her"


def test_an_unknown_source_defaults_to_hers() -> None:
    # Silence about the origin must read as "not the person", never as theirs.
    assert _curiosity_origin({}) == "her"
    assert _curiosity_origin({"source": ""}) == "her"
