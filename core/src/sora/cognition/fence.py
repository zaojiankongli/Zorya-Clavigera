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
