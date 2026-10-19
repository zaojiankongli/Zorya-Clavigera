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
APP = REPO / "shell" / "src" / "App.vue"


def test_a_streaming_reply_has_no_bubble_in_the_conversation() -> None:
    pane = PANE.read_text(encoding="utf-8")
    assert "visibleMessages" in pane
    assert "for (const message of visibleMessages.value)" in pane, (
        "the rendered rows must come from the FILTERED list -- iterating the raw "
        "messages would put the loading bubble back"
    )
    assert 'm.role === "assistant" && m.status === "streaming"' in pane, (
        "the filter must exclude exactly the still-streaming assistant rows"
    )
    assert 'v-for="row in displayRows"' in pane, (
        "the conversation must render the filtered rows, not the raw message list"
    )


def test_the_waiting_hint_is_the_grey_line_under_the_conversation_name() -> None:
    """The user chose the QQ-mobile-like placement: under the name, as a grey line.

    App.vue's conversation heading ("聊聊吧" with the subtitle "此刻，和你") is where
    the indicator goes: while she is typing, that subtitle line becomes
    「早空正在输入…」. It is NOT a bubble and NOT next to the composer buttons.
    """
    app = APP.read_text(encoding="utf-8")
    assert "早空正在输入…" in app
    assert 'data-testid="conversation-typing"' in app
    heading = app.split('<div class="conversation-heading">', 1)[1].split("</div>", 1)[0]
    assert "conversation-typing" in heading, "the line belongs under the name"
    assert "此刻，和你" in heading, "the idle subtitle must come back when she stops"
    # And the composer row must NOT carry a second copy.
    pane = PANE.read_text(encoding="utf-8")
    assert "typing-hint" not in pane
    assert "早空正在输入…" not in pane


def test_a_row_without_content_renders_no_body() -> None:
    pane = PANE.read_text(encoding="utf-8")
    assert 'v-if="row.message.content" class="chat-body"' in pane, (
        "an empty bubble is the loading bubble the user asked to remove"
    )


def test_a_failed_run_still_says_why() -> None:
    """Removing the loading bubble must not remove the failure sentence (P-17)."""
    pane = PANE.read_text(encoding="utf-8")
    assert 'data-testid="chat-run-error"' in pane
    assert "message.errorText" in pane


def test_the_bubbles_look_like_a_chat_not_a_table() -> None:
    """QQ real-person style: no name label above every bubble.

    The user asked for the interface to follow 「和真人聊天」. In a real chat you
    know who spoke from the SIDE and the colour; a「你」/「早空」line above every
    row turns the conversation into a table. The bubbles themselves carry the
    identity: hers on the left in a soft fill, yours on the right in the accent
    fill, each with the tail on its own corner.
    """
    pane = PANE.read_text(encoding="utf-8")
    assert "chat-role" not in pane, "the per-row name label is what a table has"
    assert ".chat-body {" in pane
    body_rule = pane.split(".chat-body {", 1)[1].split("}", 1)[0]
    assert "border: 0" in body_rule, "QQ bubbles have no border"
    assert "border-radius: 4px 16px 16px 16px" in body_rule, (
        "her bubble keeps the tail on ITS corner"
    )
    assert ".user .chat-body" in pane
    user_rule = pane.split(".user .chat-body {", 1)[1].split("}", 1)[0]
    assert "border-radius: 16px 4px 16px 16px" in user_rule, (
        "your bubble keeps the tail on the other corner"
    )
    assert "background: var(--accent-soft)" in user_rule


def test_messages_carry_a_time_and_a_day_separator() -> None:
    """A real chat says WHEN.

    The stamp is Core's created_at for history rows and the arrival time for a
    message that just reached the window (within a second of Core creating it).
    The day separator stands between messages so "昨天那条" is not a guess.
    """
    pane = PANE.read_text(encoding="utf-8")
    assert 'data-testid="chat-time"' in pane, "the time must be on screen"
    assert 'data-testid="chat-day"' in pane, "the day separator must be on screen"
    assert "timeLabel(" in pane and "dayLabel(" in pane
    source = (REPO / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    assert "at?: string" in source, "a message must be able to carry a time"
    assert "created_at" in source, (
        "history rows take Core's created_at -- inventing a time would be a guess"
    )


def test_each_message_is_anchored_on_an_avatar() -> None:
    """QQ-style: a real chat anchors every message on a face.

    Once the name label above every bubble was removed (that was a table, not a
    chat), the SIDE and the COLOUR were the only cues for who spoke. The avatar is
    the anchor QQ uses; her side carries the monogram (her default face is Live2D,
    so there is no still image of it), yours a neutral person mark.
    """
    pane = PANE.read_text(encoding="utf-8")
    assert 'data-testid="chat-avatar"' in pane, "every row needs an avatar anchor"
    assert ".chat-avatar.assistant" in pane and ".chat-avatar.user" in pane
    assert "chat-column" in pane, "the bubble column must sit beside the avatar"
    assert "flex-direction: row-reverse" in pane, (
        "your own messages keep the avatar on the RIGHT, like QQ"
    )


def test_the_old_placeholder_wording_is_gone() -> None:
    pane = PANE.read_text(encoding="utf-8")
    without_hint = pane.replace("早空正在输入…", "")
    assert "正在输入…" not in without_hint
    assert "正在回应" not in pane
