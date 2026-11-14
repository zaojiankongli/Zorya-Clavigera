"""Every consumer of the stored mood must SAY whether it means "now" (P-341).

A mood row is a reading with a freshness window (mood_vocab owns it: 12 h, because
mood_state has no decay path). Reading it is never the whole job -- the consumer also
has to decide which of two things it is:

* a surface that presents her state AS NOW  -> gate on `mood_if_current`;
* a record of what happened (diary row, diagnostics snapshot) -> use the raw row, and
  say why, because erasing history to make the present tense comfortable is a lie too.

That decision was skipped four times in a row, each time in a different place:

    P-337  presentation.get   the face kept smiling a mood from days ago
    P-338  emotion.get        suggested_presentation did the same, next to a correct face
    P-338  voice.py           the TTS style line flavoured "now" with an old mood
    P-340  diary.py           the word was STORED in the row and shown on the card

Every fix was the same three lines, and each round discovered the next one by hand.
This gate makes the decision explicit per call site, so the fifth one has to be named.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "core" / "src" / "sora"

#: (relative path, enclosing function) -> decision.
#: "current" means the function must gate on mood_if_current; "record" means the raw
#: row is deliberate and the reason is written down here.
DECISIONS: dict[tuple[str, str], tuple[str, str]] = {
    ("application/diary.py", "_material"): (
        "current",
        "the mood WORD is stored on the row and printed by DiaryCard; an old one would"
        " become a permanent label on the day (P-340)",
    ),
    ("ipc/handlers/presentation.py", "presentation_get"): (
        "current",
        "this IS the face (P-337)",
    ),
    ("ipc/handlers/self_model.py", "emotion_get"): (
        "current",
        "suggested_presentation is a face suggestion, the same claim in another shape"
        " (P-338)",
    ),
    ("ipc/handlers/self_model.py", "mood_get"): (
        "record",
        "returns the stored row itself; a caller asking for the row must get the row",
    ),
    ("ipc/handlers/system.py", "core_snapshot"): (
        "record",
        "a diagnostics snapshot: it reports what is stored, not how she feels now",
    ),
    # P-338 established the rule at the IPC handler; live-presence R1 moved the
    # body into one shared function because the runtime now speaks the same
    # sentences without an IPC round trip. Same claim, one site.
    ("presence/voice_style.py", "tts_style_line"): (
        "current",
        "colours the tone of the sentence spoken right now (P-338, moved in R1)",
    ),
    ("runtime/contributors.py", "mood"): (
        "current",
        "the prompt line ships only while the row is recent (the original rule)",
    ),
}


def _functions(tree: ast.AST) -> list[tuple[int, int, str]]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(node, "end_lineno", node.lineno)
            out.append((node.lineno, end, node.name))
    return out


def _innermost(functions: list[tuple[int, int, str]], line: int) -> str:
    covering = [f for f in functions if f[0] <= line <= f[1]]
    if not covering:
        return "<module>"
    # Narrowest wins: a nested helper owns its own calls.
    return min(covering, key=lambda f: f[1] - f[0])[2]


_SOURCES: dict[str, list[str]] = {}


def _gated(rel: str, name: str) -> bool:
    """True when `name` has a current_mood() read AND applies mood_if_current to it.

    Two legitimate shapes, both accepted because both state the decision:

        mood = mood_if_current(await store.current_mood())     # wrap the read
        if is_current(mood_if_current(raw)): ...              # gate at the use site

    `self_model.emotion_get` needs the second: it returns the RAW row (the stored fact)
    and gates only the `suggested_presentation` face it derives from it. The first version
    of this check demanded the wrapped shape and therefore failed that correct entry --
    measured. What it must NOT accept is the mere NAME: an `import mood_if_current`
    satisfied the previous text scan even after the call was replaced, and a planted
    un-gated read slipped through. So this looks for a CALL, inside this function.
    """

    tree = ast.parse("\n".join(_SOURCES[rel]))
    functions = _functions(tree)
    reads = False
    gated = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _innermost(functions, node.lineno) != name:
            continue
        callee = ast.unparse(node.func).split(".")[-1]
        if callee == "current_mood":
            reads = True
        elif callee == "mood_if_current":
            gated = True
    return reads and gated

def test_every_mood_consumer_declares_which_kind_it_is() -> None:
    """A NEW read of the stored mood must be classified, not just wired up."""

    found: dict[tuple[str, str], int] = {}
    _SOURCES.clear()
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if ".current_mood(" not in text:
            continue
        rel = path.relative_to(SRC).as_posix()
        _SOURCES[rel] = text.splitlines()
        functions = _functions(ast.parse(text))
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.Call):
                continue
            parts = ast.unparse(node.func).split(".")
            if parts[-1] != "current_mood":
                continue
            key = (rel, _innermost(functions, node.lineno))
            found[key] = found.get(key, 0) + 1

    unreviewed = sorted(set(found) - set(DECISIONS))
    assert not unreviewed, (
        "these read the stored mood without saying whether they mean \"now\" or a"
        f" record: {unreviewed}. Add a DECISIONS entry -- a now-shaped surface must gate"
        " on mood_if_current (see P-337/P-338/P-340 for what happens otherwise)."
    )

    stale = sorted(set(DECISIONS) - set(found))
    assert not stale, f"these no longer read the mood, drop them: {stale}"

    for key, decision in DECISIONS.items():
        kind, reason = decision
        assert reason.strip(), f"{key} needs a stated reason"
        assert found[key] == 1, (
            f"{key} reads the mood {found[key]}x; the entry assumes one site"
        )
        if kind != "current":
            continue
        rel, name = key
        # P-341: the check is the CALL, not the word. The first version looked for
        # "mood_if_current" in the function body -- and the `from ... import
        # mood_if_current` line satisfied it even after the call itself was replaced,
        # so a planted un-gated read slipped straight through (measured). A text scan
        # for a name is not a check that a gate is applied; walk the AST instead: the
        # `current_mood` call must sit INSIDE a `mood_if_current(...)` call.
        assert _gated(rel, name), (
            f"{rel}::{name} presents her state as now but its current_mood() call is"
            " not wrapped in mood_if_current -- a stale row would speak in the present"
            " tense (P-337/P-338/P-340 all looked exactly like this)"
        )


def test_the_classification_covers_both_kinds() -> None:
    """If every entry were "current", the record/now distinction would be untested."""

    kinds = {kind for kind, _reason in DECISIONS.values()}
    assert kinds == {"current", "record"}, kinds
