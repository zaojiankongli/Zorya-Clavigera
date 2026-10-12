"""History view compaction: what the model sees, bounded (H3).

SQLite is the fact store and its rows never shrink; this module only bounds
the *view* handed to the model each turn. All stages are deterministic and
LLM-free: long-term fact retention already belongs to the memory system, so
compaction owes the raw window a bound, not a second memory (spec:
context-compaction-20261012.md §1.1).

The bound is absolute. Head/tail protection is an ordering preference, not a
guarantee that can outweigh the bound: when the protected zone itself cannot
fit, the oldest of the protected tail yields first, then the head (minus its
first message), and finally the first message itself is squeezed to fit.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sora.runtime.context import estimate_token_cost

# Honest-degradation marker appended to a squeezed message. The model must be
# able to tell "this turn was shortened" from "this is all there was".
_TRUNCATION_MARK = "…[早前内容已压缩]"
# Single placeholder when messages between survivors were dropped, so the
# model reads a gap as curation, not corruption. Inserted once.
_GAP_PLACEHOLDER = "[此前的部分早期对话未展示]"


@dataclass(frozen=True, slots=True)
class HistoryView:
    """The bounded per-turn view plus its provenance counters."""

    messages: tuple[dict[str, Any], ...]
    original_count: int
    kept_head: int
    kept_tail: int
    truncated_messages: int
    dropped_messages: int
    estimated_tokens: int
    head_ids: tuple[str, ...]


def _cost(messages: Sequence[dict[str, Any]]) -> int:
    return sum(estimate_token_cost(m["content"]) for m in messages)


def _squeeze(msg: dict[str, Any], cap: int) -> dict[str, Any]:
    return {"role": msg["role"], "content": msg["content"][:cap] + _TRUNCATION_MARK}


def build_history_view(
    rows: Sequence[Any],
    *,
    max_history_tokens: int,
    head_keep: int = 2,
    tail_keep: int = 8,
    per_message_cap: int = 1200,
) -> HistoryView:
    """Bound the model-facing view of ``rows`` (chronological order).

    Pass-through when everything fits: a short session must see zero behavior
    change. Under overflow the squeeze/drop order is: middle per-message
    squeeze, middle drop oldest-first, protected-tail drop oldest-first, head
    drop (first message last), first-message squeeze. The most recent turns
    always outlive older ones; the first meeting outlives everything but the
    bound.
    """

    if max_history_tokens <= 0:
        raise ValueError("max_history_tokens must be positive")
    if head_keep < 0 or tail_keep < 0 or per_message_cap <= 0:
        raise ValueError("head_keep/tail_keep must be >= 0, per_message_cap positive")

    usable = [
        (row, str(getattr(row, "id", index)))
        for index, row in enumerate(rows)
        if getattr(row, "content", None)
    ]
    messages = [{"role": row.role, "content": row.content} for row, _ in usable]
    ids = [row_id for _, row_id in usable]
    original_count = len(messages)
    total = _cost(messages)
    if total <= max_history_tokens:
        return HistoryView(
            messages=tuple(messages),
            original_count=original_count,
            kept_head=original_count,
            kept_tail=original_count,
            truncated_messages=0,
            dropped_messages=0,
            estimated_tokens=total,
            head_ids=tuple(ids[:head_keep]),
        )

    # Tail claims its window first: with fewer messages than head_keep +
    # tail_keep, the newest messages are the tail -- the head may shrink to
    # just the first meeting, but the newest must never land in a droppable
    # zone merely because the conversation is short.
    kept_tail = min(tail_keep, original_count)
    kept_head = min(head_keep, original_count - kept_tail)
    middle_end = original_count - kept_tail
    head: list[dict[str, Any]] = messages[:kept_head]
    middle: list[dict[str, Any]] = messages[kept_head:middle_end]
    tail: list[dict[str, Any]] = messages[middle_end:]

    # Phase A: squeeze middle messages over the per-message cap.
    truncated = 0
    squeezed: list[dict[str, Any]] = []
    for msg in middle:
        if len(msg["content"]) > per_message_cap:
            truncated += 1
            squeezed.append(_squeeze(msg, per_message_cap))
        else:
            squeezed.append(msg)
    middle_dropped = 0
    # Phase B: drop middle messages oldest-first while over budget.
    while _cost(head) + _cost(squeezed) + _cost(tail) > max_history_tokens and squeezed:
        squeezed.pop(0)
        middle_dropped += 1
    # Phase C: the protected tail yields oldest-first while over budget --
    # recency wins: the newest tail message outlives the oldest tail message.
    tail_dropped = 0
    while _cost(head) + _cost(squeezed) + _cost(tail) > max_history_tokens and len(tail) > 1:
        tail.pop(0)
        tail_dropped += 1
    # Phase D: the head yields from its second message while over budget.
    head_dropped = 0
    while _cost(head) + _cost(squeezed) + _cost(tail) > max_history_tokens and len(head) > 1:
        head.pop()
        head_dropped += 1
    dropped = middle_dropped + tail_dropped + head_dropped
    placeholder_cost = estimate_token_cost(_GAP_PLACEHOLDER)

    # Phase E (pathological bounds only): squeeze survivors until the view
    # fits. A converging loop instead of a fixed two-step patch: each pass
    # re-fits the largest contributor against the room the others leave, and
    # every pass strictly shrinks total cost, so it terminates. Priority
    # order keeps the newest message the most intact: head first, then
    # remaining middle, then the last tail message.
    def _fit_to(room_tokens: int, msg: dict[str, Any]) -> dict[str, Any]:
        if room_tokens <= 0:
            # Pathological bound: keep only the honest marker, nothing else.
            return {"role": msg["role"], "content": _TRUNCATION_MARK}
        # estimate_token_cost ceils per message, so the char budget needs a
        # full token's rounding allowance AND the fit must actually lower the
        # billed cost -- otherwise a 210-char message "fits" 202 chars while
        # still billing the same tokens. Shave in 4-char steps until the
        # billed cost is strictly below room_tokens.
        target = min(len(msg["content"]), 4 * (room_tokens - 1) - len(_TRUNCATION_MARK))
        target = max(1, target)
        while (
            target > 1
            and estimate_token_cost(msg["content"][:target] + _TRUNCATION_MARK)
            > room_tokens
        ):
            target -= 4
        kept = max(1, target)
        return {"role": msg["role"], "content": msg["content"][:kept] + _TRUNCATION_MARK}

    def _reserved() -> int:
        return placeholder_cost if dropped else 0

    passes = 0
    while (
        _cost(head) + _cost(squeezed) + _cost(tail) + _reserved() > max_history_tokens
        and passes < 4 * original_count + 8
    ):
        passes += 1
        others = _cost(squeezed) + _cost(tail) + _reserved()
        if head and (others >= max_history_tokens or _cost(head) > max_history_tokens - others):
            # Room for head[0] is what everything else leaves, including
            # head[1:].
            room = max_history_tokens - others - _cost(head[1:])
            before = estimate_token_cost(head[0]["content"])
            head = [_fit_to(room, head[0]), *head[1:]]
            if estimate_token_cost(head[0]["content"]) < before:
                truncated += 1
                continue
            # Could not shrink further (already marker-only); give up head.
            head = []
            dropped += 1
            continue
        if squeezed:
            # Remaining middle messages die before the protected zones shrink
            # any further.
            squeezed.pop(0)
            dropped += 1
            continue
        if tail:
            # Squeeze the heaviest tail message (never the newest first):
            # with a small bound the expensive older tail entry is what
            # blocks the fit, not the latest one. Its room is what ALL other
            # survivors leave -- including the other tail messages.
            heaviest = max(
                range(len(tail)),
                key=lambda i: estimate_token_cost(tail[i]["content"]),
            )
            room = (
                max_history_tokens
                - _cost(head)
                - _cost(squeezed)
                - _reserved()
                - sum(
                    estimate_token_cost(m["content"])
                    for i, m in enumerate(tail)
                    if i != heaviest
                )
            )
            before = estimate_token_cost(tail[heaviest]["content"])
            tail[heaviest] = _fit_to(room, tail[heaviest])
            if estimate_token_cost(tail[heaviest]["content"]) < before:
                truncated += 1
                continue
            # The newest message is never dropped outright: the tail-
            # protection spirit survives Phase E, where it degrades to a
            # marker-only line instead of vanishing.
            break

    out: list[dict[str, Any]] = [*head]
    # Any drop leaves a gap between survivors; the placeholder names it once.
    if dropped:
        out.append({"role": "assistant", "content": _GAP_PLACEHOLDER})
    out.extend(squeezed)
    out.extend(tail)
    return HistoryView(
        messages=tuple(out),
        original_count=original_count,
        kept_head=len(head),
        kept_tail=len(tail),
        truncated_messages=truncated,
        dropped_messages=dropped,
        estimated_tokens=_cost(out),
        head_ids=tuple(ids[: len(head)]),
    )
