"""`status.error` carries the Core's own multi-line output, so it must render.

The chain this guards, built over three rounds:

  1. `create_engine` refuses a page key against a plaintext database and raises
     `PlaintextDatabaseWithKeyError` (11.6);
  2. `app.open_store` logs a sentence naming the condition and the remedy;
  3. `core_process::with_tail` carries the Core's last output lines into
     `CoreStatus.error` instead of only `core exited early: 1`;
  4. `App.vue` renders that string as `<p v-if="status?.error" class="error">`.

Step 4 is the one a user actually reads, and it was broken in two ways that
were MEASURED in a real browser (594px of content in a 420px box; newlines
collapsed to spaces so the reason, the exception line and a file path ran
together into one paragraph). The fix is the `.error` rule in App.vue.

This test is a static guard, not a browser measurement: it asserts the rule
still exists and still carries the two declarations that fix those two
defects. Deleting either one re-breaks the display, and no Core-side test would
notice -- which is exactly how the defect survived three rounds.
"""

from __future__ import annotations

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "shell" / "src" / "App.vue"

# The rendered element, as App.vue writes it.
_ERROR_ELEMENT = re.compile(r'v-if="status\?\.error"\s+class="error"')
# `.error { ... }` inside the component's <style> block.
_ERROR_RULE = re.compile(r"(?m)^\s*\.error\s*\{(?P<body>[^}]*)\}")


def _style_block() -> str:
    source = APP.read_text(encoding="utf-8")
    start = source.index("<style")
    end = source.rindex("</style>")
    assert start < end, "App.vue has no <style> block; this guard no longer applies"
    return source[start:end]


def test_the_core_error_is_rendered_from_the_status_field() -> None:
    """Anchor the guard: if the element moves, the rule below is meaningless."""
    source = APP.read_text(encoding="utf-8")
    assert _ERROR_ELEMENT.search(source), (
        "App.vue no longer renders status.error through class=\"error\"; "
        "the display rule guarded here may now be attached to something else"
    )


def test_the_error_rule_preserves_line_breaks_and_wraps() -> None:
    """Both declarations, because each fixes a separately measured defect.

    `white-space: normal` (the browser default) collapses the newlines, which
    is what made the actionable sentence inseparable from the traceback noise.
    Without `overflow-wrap`, a long unbroken Windows path overflows the box.
    """
    match = _ERROR_RULE.search(_style_block())
    assert match is not None, (
        "App.vue has no `.error` rule, so status.error renders with browser "
        "defaults: newlines collapse and long paths overflow"
    )
    body = match.group("body")
    assert "white-space" in body and "pre-wrap" in body, (
        "`.error` must set white-space: pre-wrap, or the Core's line structure "
        "is destroyed and the multi-line message becomes one paragraph"
    )
    assert "overflow-wrap" in body, (
        "`.error` must set overflow-wrap, or a long path overflows the panel "
        "(measured: 594px of content in a 420px container)"
    )
