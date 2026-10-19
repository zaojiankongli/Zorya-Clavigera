"""Every Core error code must have a Chinese sentence in the shell.

WHY THIS EXISTS
---------------
Measured 2026-10-18: Core has 203 ``make_error(...)`` call sites, 167 messages are
English-only and only 2 are Chinese. (Re-measured 2026-10-19: 209 call sites, **every
code literal** -- the "34 dynamic codes" once recorded here counted the MESSAGE argument;
see the closure test.) Those messages are DIAGNOSES and Core should keep
forwarding them verbatim (`test_the_refusal_names_the_state_it_found` pins that). What
was wrong is that the shell put the diagnosis where a user reads it: `useCompanion`
rejected with `payload.message`, and 9 panels both print an error binding and assign one
from an IPC catch.

The fix lives at the shell boundary, keyed on the machine-readable CODE
(`shell/src/lib/coreErrorText.ts`). This test keeps that table honest: the table and
Core's actual vocabulary are cross-checked, so a new `make_error("new_code", ...)` fails
the suite until someone writes its sentence. Without that link the table silently rots
and the English starts leaking back through the fallback.

Both directions are asserted: a code Core emits with no entry, and an entry for a code
Core no longer emits (which would look like coverage while describing nothing).
"""

from __future__ import annotations

import ast
import pathlib
import re

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
SRC = REPO / "core" / "src" / "sora"
SHELL_MAP = REPO / "shell" / "src" / "lib" / "coreErrorText.ts"


def _core_codes() -> set[str]:
    """Every code passed as a LITERAL first argument to make_error(...).

    Scans ALL of `core/src/sora`, not only `ipc/handlers`: measured 2026-10-19, the
    transport layer emits three codes the old handler-only scan never saw
    (`bad_request`, `unauthorized`, `unsupported_protocol` in `ipc/server.py`), so they
    were falling back to the generic sentence while this test looked green. The shell
    renders an IPC error the same way wherever it originates, so the vocabulary must be
    collected from the whole package.
    """
    codes: set[str] = set()
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name != "make_error" or not node.args:
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                codes.add(first.value)
    return codes


def _shell_entries() -> dict[str, str]:
    """The CORE_ERROR_TEXT table, parsed out of the TypeScript module."""
    text = SHELL_MAP.read_text(encoding="utf-8")
    block = text.split("export const CORE_ERROR_TEXT", 1)
    assert len(block) == 2, "CORE_ERROR_TEXT is gone from the shell mapping module"
    body = block[1].split("};", 1)[0]
    entries = dict(re.findall(r'^\s*([a-z_]+):\s*"([^"]+)",\s*$', body, flags=re.M))
    assert entries, "the CORE_ERROR_TEXT table parsed as empty"
    return entries


@pytest.fixture(scope="module")
def core_codes() -> set[str]:
    codes = _core_codes()
    assert len(codes) >= 25, (
        f"the scan found only {len(codes)} codes; it is probably not reading "
        "core/src/sora any more"
    )
    return codes


def test_every_core_error_code_has_a_chinese_sentence(core_codes: set[str]) -> None:
    """A missing entry falls back to a generic sentence -- the diagnosis still shows,
    but the readable part is lost, which is the whole point of the mapping."""
    entries = _shell_entries()
    missing = sorted(core_codes - set(entries))
    assert not missing, (
        "these Core error codes have no Chinese sentence in "
        f"shell/src/lib/coreErrorText.ts: {missing}. Add one (or the generic fallback "
        "becomes the user's whole message)."
    )


def test_the_shell_map_has_no_entry_for_a_code_core_no_longer_emits(
    core_codes: set[str],
) -> None:
    """An orphan entry reads like coverage but describes nothing."""
    orphans = sorted(set(_shell_entries()) - core_codes)
    assert not orphans, (
        f"these codes are in the shell map but not emitted by Core any more: {orphans}. "
        "Either the code was renamed (update the entry) or it was removed (drop it)."
    )


def test_every_sentence_is_chinese_and_distinct(core_codes: set[str]) -> None:
    """Two checks that keep the table useful rather than merely present.

    * Chinese: an English value would reproduce the defect this table exists to fix.
    * Distinct: 26 codes sharing one sentence tells the user nothing about which
      operation failed, and a copy-paste slip is the way that happens.
    """
    entries = _shell_entries()
    cjk = re.compile(r"[\u4e00-\u9fff]")
    not_chinese = sorted(code for code, text in entries.items() if not cjk.search(text))
    assert not not_chinese, f"these entries are not Chinese: {not_chinese}"

    seen: dict[str, str] = {}
    duplicates: list[str] = []
    for code, text in sorted(entries.items()):
        if text in seen:
            duplicates.append(f"{code} == {seen[text]} ({text})")
        seen[text] = code
    assert not duplicates, f"distinct codes must not share one sentence: {duplicates}"

    # An entry equal to the FALLBACK is indistinguishable from having no entry at all:
    # the user reads the same generic sentence either way, so the mapping contributes
    # nothing for that code. (Found by mutation: duplicating the fallback text survived
    # the check above, which only compared entries against each other.)
    fallback = re.search(
        r'CORE_ERROR_FALLBACK\s*=\s*"([^"]+)"', SHELL_MAP.read_text(encoding="utf-8")
    )
    assert fallback is not None, "CORE_ERROR_FALLBACK is gone; the mapping has no default"
    same_as_fallback = sorted(code for code, text in entries.items() if text == fallback.group(1))
    assert not same_as_fallback, (
        f"these codes are mapped to the generic fallback {fallback.group(1)!r}, which is "
        f"the same text an UNMAPPED code produces: {same_as_fallback}. Write a sentence "
        "that says which operation failed."
    )


def test_the_helper_keeps_the_diagnosis_rather_than_dropping_it() -> None:
    """The diagnosis is the whole explanation for many errors (a terminal goal state,
    for one), and the boot log is not where a user looks."""
    text = SHELL_MAP.read_text(encoding="utf-8")
    body = text.split("export function describeCoreError", 1)[1].split("\n}", 1)[0]
    assert "diagnosis" in body and "sentence" in body, (
        "describeCoreError must combine a Chinese sentence with the diagnosis"
    )
    assert "CORE_ERROR_FALLBACK" in body, (
        "an unknown code must still produce a readable sentence, not an empty string"
    )


def test_the_two_boundary_sites_use_the_mapping() -> None:
    """The mapping only helps where Core errors become user-visible state.

    Measured: `useCompanion` is where an IPC error is turned into a rejected Error
    (consumed by the panels' catch blocks) and where an unsolicited error is assigned
    to the app-level banner. Both were passing `payload.message` straight through.
    """
    companion = (REPO / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    assert "describeCoreError(reply.payload.code, reply.payload.message)" in companion, (
        "the command-reply rejection must go through the mapping"
    )
    assert "describeCoreError(p.code, p.message)" in companion, (
        "the app-level error banner must go through the mapping"
    )
    assert 'String(reply.payload.message ?? "请求失败")' not in companion, (
        "the raw-message path is back; that is the defect this replaced"
    )
