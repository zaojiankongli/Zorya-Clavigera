"""QQ-style bubbles: no placeholder bubble while a reply is still arriving.

2026-10-19, the user's own words: 「我不喜欢那个他回复会加载那种气泡，发了就发了，没发就没发」,
and then 「学习qq那种的」. QQ does not put a loading bubble in the conversation -- the
message appears when it is finished, and the only hint while waiting is a small line
next to the input box. Before this, the pane rendered an empty bubble with「正在输入…」
or「正在回应」and then filled it word by word.

These checks pin the four rules of that behaviour, statically:

  1. a still-streaming assistant row is filtered out of the conversation;
  2. the waiting hint lives next to the composer, not in the conversation;
  3. a row without content renders no body (an empty bubble IS the thing to remove),
     while a FAILED run still shows its reason (P-17) -- the two must not be confused:
     "no bubble yet" and "the bubble says what went wrong" are different things;
  4. the old in-conversation wording is gone.
"""

from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
PANE = REPO / "shell" / "src" / "components" / "ChatPane.vue"


def test_a_streaming_reply_has_no_bubble_in_the_conversation() -> None:
    pane = PANE.read_text(encoding="utf-8")
    assert "visibleMessages" in pane
    assert 'm.role === "assistant" && m.status === "streaming"' in pane, (
        "the filter must exclude exactly the still-streaming assistant rows"
    )
    assert 'v-for="message in visibleMessages"' in pane, (
        "the conversation must render the filtered list, not the raw one"
    )


def test_the_waiting_hint_is_next_to_the_composer() -> None:
    pane = PANE.read_text(encoding="utf-8")
    assert "早空正在输入…" in pane
    assert 'data-testid="typing-hint"' in pane
    composer = pane.split('<form class="composer"', 1)[1]
    assert "typing-hint" in composer, "the hint belongs to the composer, not the log"
    log = pane.split('<div class="chat-log"', 1)[1].split('<form class="composer"', 1)[0]
    assert "typing-hint" not in log


def test_a_row_without_content_renders_no_body() -> None:
    pane = PANE.read_text(encoding="utf-8")
    assert '<div v-if="message.content" class="chat-body">' in pane, (
        "an empty bubble is the loading bubble the user asked to remove"
    )


def test_a_failed_run_still_says_why() -> None:
    """Removing the loading bubble must not remove the failure sentence (P-17)."""
    pane = PANE.read_text(encoding="utf-8")
    assert 'data-testid="chat-run-error"' in pane
    assert "message.errorText" in pane


def test_the_old_placeholder_wording_is_gone() -> None:
    pane = PANE.read_text(encoding="utf-8")
    without_hint = pane.replace("早空正在输入…", "")
    assert "正在输入…" not in without_hint
    assert "正在回应" not in pane
