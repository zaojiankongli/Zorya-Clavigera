"""Output-side sanitizing of memory-injection fence markers (H3).

Injection tags are SYSTEM RESERVED WORDS (design:
memory-fence-output-sanitize-20261010, borrowed from Hermes
``agent/memory_manager.py:163``): user text and model text that happens to
contain ``<memory-context>``-shaped markers must never survive into the
evidence store, the persisted history, or the rendered UI — otherwise a
quotation of the system's injection format becomes raw material for forged
injections once a fence-style channel ever exists.

The strip is OBSERVABLE, not silent: removed markers leave a
``[已移除的注入样式标签]`` placeholder so a debugger can see that a strip
happened. This is a format-forgery guard only; it is not a security proof
that fenced text cannot influence the model (the borrowing survey and the
Hermes docs both say so explicitly).
"""

from __future__ import annotations

import re

_FENCED_BLOCK_RE = re.compile(
    r"<\s*memory-context[^>]*>[\s\S]*?<\s*/\s*memory-context\s*>",
    re.IGNORECASE,
)
_OPEN_TAG_RE = re.compile(r"<\s*memory-context[^>]*/?>", re.IGNORECASE)
_CLOSE_TAG_RE = re.compile(r"<\s*/\s*memory-context\s*>", re.IGNORECASE)
# The Hermes system-note line, exact shape only. Deliberately NOT a
# generalized "[System note:" deletion — that would eat ordinary bracketed
# text a user is quoting.
_SYSTEM_NOTE_RE = re.compile(
    r"\[System note:[^\]]*NOT new user input[^\]]*\]",
    re.IGNORECASE,
)
# Pre-filter: the fast no-marker path must not pay for the four subs. The
# hint tolerates the SAME whitespace/case variants as the strip regexes —
# a spaced variant like "< MEMORY-CONTEXT >" that the hint misses would
# short-circuit past the strip entirely (the exact bug the unit tests
# caught in the first two pre-check drafts).
_MARKER_HINT_RE = re.compile(r"<\s*/?\s*memory-context|not new user input", re.IGNORECASE)

_PLACEHOLDER = "[已移除的注入样式标签]"


def sanitize_injected_fences(text: str) -> str:
    """Return ``text`` with fence markers replaced by a visible placeholder.

    Byte-identical (same object) when no marker hint is present, so the
    persistence hot path pays one prefilter scan per write instead of four
    regex passes (H3 §S3 hot-path pre-registration).
    """

    if _MARKER_HINT_RE.search(text) is None:
        return text
    cleaned = _FENCED_BLOCK_RE.sub(_PLACEHOLDER, text)
    cleaned = _OPEN_TAG_RE.sub(_PLACEHOLDER, cleaned)
    cleaned = _CLOSE_TAG_RE.sub(_PLACEHOLDER, cleaned)
    cleaned = _SYSTEM_NOTE_RE.sub(_PLACEHOLDER, cleaned)
    return cleaned


# ---------------------------------------------------------------------------
# H4: the streaming variant (design: stream-scrubber-20261012).
#
# Stream deltas are split arbitrarily, so a marker can straddle two adjacent
# chunks and the static strip misses it in BOTH halves (neither half is a
# complete marker). The scrubber holds back any tail that could still GROW
# into a marker and emits text only once it is provably clean.
#
# "Could still grow into a marker" is characterized by REGEX, not by a
# hand-written character walk: a suffix is a potential head iff it fullmatches
# one of the two growing-head patterns below. The nested optional groups are
# GENERATED from the literal head strings, so the pattern is balanced by
# construction -- the first draft hand-wrote them, got the parentheses wrong,
# and broke collection of the entire suite (spec §1.1 invariant 5). A
# generator cannot have that failure mode.
# ---------------------------------------------------------------------------

_TAG_NAME = "memory-context"
_NOTE_HEAD = "System note:"
# The static strip is unbounded (`[^>]*` / `[^\]]*`), so a growing attribute
# run or note body could hold the stream forever. Real injected markers are
# far shorter than this; past the bound the tail is treated as plain text --
# a documented deviation (stream-scrubber §1.1 invariant 3).
_MAX_HOLD_CHARS = 256
# How much of a pending (open-but-unclosed) fenced BLOCK may be held while
# waiting for its close tag. The body belongs to the block and is stripped
# with it; past this bound the stream degrades to the static unclosed-tag
# behaviour (strip the tag, keep the body) rather than stalling the turn.
_MAX_BLOCK_HOLD_CHARS = 4096


def _growing_head_pattern(head: str, complete_tail: str = "") -> str:
    """Regex matching every prefix of ``head``; ``complete_tail`` extends a
    COMPLETE head only.

    ``_growing_head_pattern("memory-context", r"[^>]*")`` yields
    ``(?:m(?:e(?:m(?:o(?:r(?:y(?:-(?:c(...)?)?)?)?)?)?)?[^>]*)?)?``-shaped
    nesting: any truncated form of the name -- including the EMPTY name, so
    a bare ``<`` is still a potential head -- ends the text; the full name
    is the only way to reach ``complete_tail``. Built inside-out one
    character at a time, so every group is balanced by construction.
    """
    pattern = complete_tail
    for character in reversed(head):
        pattern = f"(?:{re.escape(character)}(?:{pattern})?)?"
    return pattern


# A held suffix must fullmatch one of these. Tag head: ``<`` + tolerated
# whitespace + optional ``/`` (close form) + a possibly-incomplete
# ``memory-context`` name +, once the name is complete, an attribute run that
# has not seen ``>`` yet (``<memory-context x=1`` is still waiting for its
# ``>`` and must not be released mid-attribute). Note head: ``[`` + a
# possibly-incomplete ``System note:`` head + a body that has not seen ``]``
# yet. Over-holds that can never complete (e.g. ``</memory-context x``) are
# fine: they self-correct on the closing bracket or the hold bound.
_TAG_HEAD_PREFIX_RE = re.compile(
    r"<\s*/?\s*" + _growing_head_pattern(_TAG_NAME, r"[^>]*") + r"$",
    re.IGNORECASE,
)
_NOTE_HEAD_PREFIX_RE = re.compile(
    r"\[" + _growing_head_pattern(_NOTE_HEAD, r"[^\]]*") + r"$",
    re.IGNORECASE,
)


def _unclosed_open_index(text: str) -> int:
    """Index of the first open tag whose close tag has not arrived, else -1.

    Complete blocks are stepped over, so a later unclosed tag is still found
    (``<a>x</a> <a>y`` holds from the second ``<a>``).
    """
    position = 0
    while True:
        opened = _OPEN_TAG_RE.search(text, position)
        if opened is None:
            return -1
        closed = _CLOSE_TAG_RE.search(text, opened.end())
        if closed is None:
            return opened.start()
        position = closed.end()


def _potential_head_start(text: str) -> int:
    """Leftmost index of a suffix of ``text`` that could grow into a marker.

    ``len(text)`` when no suffix qualifies (the text is provably clean). The
    leftmost (longest) qualifying suffix is chosen so the whole potential
    marker is held, not just its tail. Candidates longer than
    ``_MAX_HOLD_CHARS`` are skipped -- they can no longer be held, but a
    LATER bracket may still start a short, viable head.
    """
    for index, character in enumerate(text):
        if character == "<":
            if (
                len(text) - index <= _MAX_HOLD_CHARS
                and _TAG_HEAD_PREFIX_RE.fullmatch(text, index)
            ):
                return index
        elif character == "[":
            if (
                len(text) - index <= _MAX_HOLD_CHARS
                and _NOTE_HEAD_PREFIX_RE.fullmatch(text, index)
            ):
                return index
    return len(text)


def _split_clean(cleaned: str) -> tuple[str, str]:
    """Split sanitized text into (emittable prefix, held potential head)."""
    cut = _potential_head_start(cleaned)
    return cleaned[:cut], cleaned[cut:]


class StreamingScrubber:
    """Cross-delta fence stripping: emits only provably-clean prefixes.

    ``feed(delta)`` returns what is safe to broadcast and persist now;
    ``flush()`` releases the held tail when the stream ends. Holdback is
    bounded by ``_MAX_HOLD_CHARS`` (a single growing head) and
    ``_MAX_BLOCK_HOLD_CHARS`` (an open-but-unclosed block).
    """

    __slots__ = ("_hold", "_done")

    def __init__(self) -> None:
        self._hold = ""
        self._done = False

    def feed(self, delta: str) -> str:
        """Consume one stream delta; return the clean, emittable text."""
        if self._done:
            raise RuntimeError("StreamingScrubber used after flush()")
        if not delta:
            return ""
        # Zero-regex fast path: nothing held and the delta cannot contain a
        # marker head (every head starts with "<" or "[").
        if not self._hold and "<" not in delta and "[" not in delta:
            return delta
        working = self._hold + delta
        self._hold = ""
        # Whole-block hold first: an unclosed open tag means everything after
        # it is block body. It is held (bounded) until the close tag arrives
        # so the block collapses to ONE placeholder exactly like the static
        # paired-block regex -- the body must not leak between placeholders.
        block_start = _unclosed_open_index(working)
        if block_start != -1 and len(working) - block_start <= _MAX_BLOCK_HOLD_CHARS:
            emit, held_head = _split_clean(
                sanitize_injected_fences(working[:block_start])
            )
            # A trailing head fragment in the prefix rides with the block.
            self._hold = held_head + working[block_start:]
            return emit
        emit, held = _split_clean(sanitize_injected_fences(working))
        self._hold = held
        return emit

    def flush(self) -> str:
        """End of stream: release the held tail.

        A held run never completed into a marker (no ``>``, no closing
        ``]``), so what is released is a fragment the static strip also
        leaves alone. If it *is* an unclosed open tag, the static strip
        removes the tag and keeps the body -- the same degradation the
        static path applies to broken tags.
        """
        held = self._hold
        self._hold = ""
        self._done = True
        if not held:
            return ""
        return sanitize_injected_fences(held)

    @property
    def held_chars(self) -> int:
        """Characters currently held back (observability for tests)."""
        return len(self._hold)
