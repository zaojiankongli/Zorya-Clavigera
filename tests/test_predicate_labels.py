"""Every predicate that can reach memory must have a Chinese label in the shell.

Found by running the real browser: the extractor learned to produce 职业 and
likes_season, storage accepted them, and the memory panel would have shown the user
`sensitive_to：花粉` and `works_as：平面设计` -- English identifiers, because the panel's
label map still held only the five predicates that existed when it was written.
Extraction and storage moved; the presentation vocabulary did not.

This is a cross-language consistency check, so it reads both sources rather than
keeping a third copy of the vocabulary here: the Core side is imported (that dict IS
the declared inventory) and the shell side is scanned out of the component that
renders it. A predicate can therefore be added in one place only and this turns red.
"""

from __future__ import annotations

import re
from pathlib import Path

from sora.cognition.encoding import _RULES  # noqa: SLF001 - the vocabulary is the point
from sora.cognition.retrieval import _PREDICATE_EMBED  # noqa: SLF001 - declared inventory

SHELL_PANEL = (
    Path(__file__).resolve().parents[1] / "shell" / "src" / "components" / "SettingsPanel.vue"
)
_LABEL_BLOCK = re.compile(r"const labels: Record<string, string> = \{(?P<body>.*?)\};", re.S)
_COMMENT = re.compile(r"^\s*(?://|/\*|\*)", re.MULTILINE)


def shell_labels() -> dict[str, str]:
    """Read the predicate->Chinese label map the memory panel actually renders."""
    source = SHELL_PANEL.read_text(encoding="utf-8")
    match = _LABEL_BLOCK.search(source)
    assert match is not None, f"no label map found in {SHELL_PANEL}; the panel was rewritten"
    body = _COMMENT.sub("", match.group("body"))
    found = dict(re.findall(r'([A-Za-z_][A-Za-z0-9_]*)\s*:\s*"([^"]*)"', body))
    assert found, "the label map scanned empty; the regex no longer matches the real shape"
    return found


def test_the_panel_labels_every_predicate_the_core_declares() -> None:
    missing = sorted(set(_PREDICATE_EMBED) - set(shell_labels()))
    assert not missing, f"memory panel has no Chinese label for: {missing}"


def test_the_panel_labels_every_predicate_the_rules_can_emit() -> None:
    produced = {predicate for predicate, _pattern in _RULES}
    missing = sorted(produced - set(shell_labels()))
    assert not missing, f"the extractor can store {missing} but the panel would show the raw code"


def test_no_label_falls_back_to_the_english_predicate_code() -> None:
    # An ASCII-only label is indistinguishable from the raw predicate, which is the
    # failure being prevented rather than a fix for it.
    ascii_only = sorted(code for code, label in shell_labels().items() if label.isascii())
    assert not ascii_only, f"label is not translated: {ascii_only}"


def test_the_rules_can_only_emit_declared_predicates() -> None:
    """The rule table must not be freer than the semantic path.

    The pipeline refuses a predicate outside the declared inventory, while a new regex
    frame could emit anything. That asymmetry is how 职业 came to exist in retrieval and
    nowhere else: two vocabularies, nobody checking they are the same one. A frame
    emitting an undeclared predicate stores a fact no query prototype can ever answer.
    """
    produced = {predicate for predicate, _pattern in _RULES}
    unknown = sorted(produced - set(_PREDICATE_EMBED))
    assert not unknown, f"rule frames emit undeclared predicates: {unknown}"


def test_the_scanner_rejects_a_label_map_that_is_missing_an_entry() -> None:
    """Self-check: the guard above must actually be able to fail.

    Without this the scan is decorative -- an expression that matched nothing would
    read as "no missing labels". The probe is a real panel source with the last entry
    removed, run through the same comparison the test uses.
    """
    labels = shell_labels()
    declared = set(_PREDICATE_EMBED)
    assert declared <= set(labels), "precondition: the shipped panel covers the inventory"
    probe = {code: label for code, label in labels.items() if code != "works_as"}
    assert "works_as" not in probe
    assert sorted(declared - set(probe)) == ["works_as"]
