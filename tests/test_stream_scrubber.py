"""Stream-scrubber unit tests (H4): cross-delta injection-fence stripping.

Design: docs/compose/spec/stream-scrubber-20261012.md §1.1/§3.

The property under test: a marker split across adjacent stream deltas must
not survive as raw text in the emitted stream — neither the broadcast delta
nor the persisted buffer. The static ``sanitize_injected_fences`` cannot do
this alone (each half is not a complete marker).
"""

from __future__ import annotations

import pytest

from sora.cognition.fence import (
    StreamingScrubber,
    sanitize_injected_fences,
)

PLACEHOLDER = "[已移除的注入样式标签]"


def _run(chunks: list[str]) -> str:
    """Feed every chunk through one scrubber and return the emitted stream."""
    scrub = StreamingScrubber()
    out: list[str] = []
    for chunk in chunks:
        out.append(scrub.feed(chunk))
    out.append(scrub.flush())
    return "".join(out)


# ---- the split that the static strip cannot see ----------------------------


def test_open_and_close_tag_split_across_deltas() -> None:
    """The motivating case: '<memory-context>' and '</memory-context>' split."""
    plain = _run(["你好 <memory-context>", "被注入的内容", "</memory-context> 再见"])
    assert "memory-context" not in plain.lower()
    assert PLACEHOLDER in plain
    assert "你好" in plain and "再见" in plain


def test_split_inside_the_tag_name() -> None:
    for pieces in (
        ["a <memo", "ry-context>", "x</memory-", "context> b"],
        ["a <memory-", "context>", "x", "</memory-context>"],
        ["a <MEMORY-", "CONTEXT>", "x", "</MEMORY-CONTEXT>"],
        ["a < memory-", "context >", "x", "</ memory-context >"],
    ):
        out = _run(pieces)
        assert "memory-context" not in out.lower(), pieces
        assert PLACEHOLDER in out, pieces


def test_close_tag_alone_split() -> None:
    out = _run(["尾 </memory-", "context>"])
    assert "memory-context" not in out.lower()
    assert PLACEHOLDER in out


def test_attribute_variant_split_at_the_angle() -> None:
    out = _run(["a <memory-context kind=", '"injected">b</memory-context> c'])
    assert "memory-context" not in out.lower()
    assert PLACEHOLDER in out


def test_system_note_split_across_deltas() -> None:
    out = _run(["a [System note: some text ", "NOT new user input] b"])
    assert "NOT new user input" not in out
    assert PLACEHOLDER in out


# ---- the clean path must be untouched and cheap ----------------------------


def test_clean_text_passes_through_byte_identical() -> None:
    assert _run(["普通的一句话", "，第二片"]) == "普通的一句话，第二片"


def test_clean_text_with_angle_brackets_survives() -> None:
    """'<' that never becomes a marker must be released, not eaten."""
    assert _run(["1 < 2 且 3 > 2"]) == "1 < 2 且 3 > 2"
    assert _run(["数学 < 符号"]) == "数学 < 符号"
    assert _run(["数组 arr[0]"]) == "数组 arr[0]"


def test_partial_name_that_never_completes_is_released() -> None:
    """'<memo' held during the stream must come back out on flush."""
    assert _run(["a <memo"]) == "a <memo"
    assert _run(["a <"]) == "a <"
    assert _run(["a ["]) == "a ["


def test_holdback_is_bounded() -> None:
    """A long '<...' run that cannot be a marker must not be held forever."""
    scrub = StreamingScrubber()
    out = scrub.feed("a <" + "x" * 400)
    assert out, "a tail that cannot become a marker must be released"
    assert scrub.held_chars <= 256


# ---- stream lifecycle ------------------------------------------------------


def test_empty_deltas_are_inert() -> None:
    scrub = StreamingScrubber()
    assert scrub.feed("") == ""
    assert scrub.feed("") == ""
    assert scrub.flush() == ""


def test_flush_is_idempotent_and_feed_after_flush_raises() -> None:
    scrub = StreamingScrubber()
    # "a " is emitted immediately; only "<memo" (a possible marker head) is
    # held back until the stream ends.
    assert scrub.feed("a <memo") == "a "
    first = scrub.flush()
    assert first == "<memo"
    assert scrub.flush() == ""
    with pytest.raises(RuntimeError):
        scrub.feed("more")


def test_stream_output_equals_static_strip_on_the_joined_text() -> None:
    """The streaming result must not be dirtier than the static strip."""
    text = (
        "前 <memory-context>注入</memory-context> 中 "
        "[System note: x NOT new user input] 后 <memory-context a=1>尾"
    )
    pieces = [text[i : i + 3] for i in range(0, len(text), 3)]
    streamed = _run(pieces)
    assert "memory-context" not in streamed.lower()
    assert "NOT new user input" not in streamed
    # Placeholder counts need not match exactly (a split block may strip into
    # more than one placeholder), but every marker must be gone.
    static = sanitize_injected_fences(text)
    assert "memory-context" not in static.lower()
