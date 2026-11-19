"""Memory, retrieval index, entities, attention and agreements.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sora.ipc.handlers.payload import DEFAULT_LIMIT, bounded_int
from sora.memory.contract import MemoryCandidate
from sora.memory.graphs import build_independent_graphs, build_native_graphs
from sora.memory.invariants import check_invariants
from sora.memory.policy import policy_snapshot
from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def memory_search(ctx: Any, envelope: Envelope) -> Envelope:
    # 统一记忆 provider 的装配点：native 与 independent 共用同一接口，
    # 具体检索路径在后续切片切换。
    provider_for_search = getattr(ctx, "memory", None)
    logger.debug(
        "memory provider: %s",
        type(provider_for_search).__name__ if provider_for_search else None,
    )
    if (
        provider_for_search is None
        or type(provider_for_search).__name__ != "IndependentMemoryProvider"
    ) and getattr(ctx, "cognition", None) is None:
        return make_error("unavailable", "cognition not initialized")
    q = str(envelope.payload.get("query", ""))
    scope = str(envelope.payload.get("scope", "private") or "private")
    if scope != "private" and scope != "world" and not scope.startswith("group:"):
        return make_error(
            "invalid_request",
            "scope must be private, world, or group:<room>",
        )
    # Bounded and validated: a bare int() here raised ValueError on
    # {"limit": "abc"}, which the dispatcher turned into `internal_error` -- a
    # malformed request reported as a Core failure, and logged as one.
    limit, error = bounded_int(envelope.payload, "limit", default=8)
    if error is not None:
        return error
    # P0-3 second half: the optional event-time window. Validated here so a
    # malformed date is a REQUEST error, not a silently-ignored filter that
    # answers "2024年的事" with every era.
    window: dict[str, str] = {}
    for key, param in (("since", "time_since"), ("until", "time_until")):
        raw = envelope.payload.get(key)
        if raw is None:
            continue
        try:
            datetime.fromisoformat(str(raw))
        except ValueError:
            return make_error(
                "invalid_request",
                f"{key} must be an ISO 8601 datetime, got {raw!r}",
            )
        window[param] = str(raw)
    # 倒置的窗口不是空结果：窗口片段对「没有事件时间」的事实是留在窗口内，
    # 所以 since > until 得到的只剩无来源事实，看着像一次正常的答案。检索侧在
    # 边界上就地抛出，这里把它变成一次可读的请求错误。
    if "time_since" in window and "time_until" in window:
        if datetime.fromisoformat(window["time_since"]) > datetime.fromisoformat(
            window["time_until"]
        ):
            return make_error(
                "invalid_request",
                "since must not be later than until",
            )
    # P-217: ask for one more than we intend to show. "There were more" is then a FACT
    # rather than a guess, and a capped search stops being silent -- the rule P-189/P-215/
    # P-216 kept applying everywhere except here, on the one list a person actually
    # reaches the cap of.
    provider = getattr(ctx, "memory", None)
    if provider is not None and type(provider).__name__ == "IndependentMemoryProvider":
        from sora.memory.contract import MemoryQuery
        from sora.memory.scope import AccessContext

        since = window.get("time_since")
        until = window.get("time_until")
        provider_result = await provider.recall(
            MemoryQuery(
                text=q,
                scope=scope,
                budget=limit + 1,
                access=AccessContext(
                    scene=(
                        "group"
                        if scope.startswith("group:")
                        else "public"
                        if scope == "world"
                        else "private"
                    ),
                    participants=(scope,) if scope.startswith("group:") else (),
                ),
                time_range=(
                    datetime.fromisoformat(since) if since else None,
                    datetime.fromisoformat(until) if until else None,
                ),
            )
        )
        provider_more = len(provider_result.hits) > limit
        provider_hits = provider_result.hits[:limit]
        return make_conversation_event(
            "memory.state",
            {
                "query": q,
                "more": provider_more,
                "shown": len(provider_hits),
                "hits": [
                    {
                        "id": hit.item.get("id"),
                        "subject": hit.item.get("subject") or "",
                        "predicate": hit.item.get("predicate") or "",
                        "object": hit.item.get("object") or "",
                        "display": hit.item.get("narrative") or "",
                        "confidence": float(
                            hit.item.get("confidence") or hit.score
                        ),
                        "source_evidence_id": hit.item.get("source") or "",
                        "created_at": hit.item.get("recorded_at") or "",
                    }
                    for hit in provider_hits
                ],
            },
        )
    hits = await ctx.cognition.search_active(q, limit=limit + 1, **window)
    more = len(hits) > limit
    hits = hits[:limit]
    return make_conversation_event(
        "memory.state",
        {
            "query": q,
            "more": more,
            "shown": len(hits),
            "hits": [
                {
                    "id": a.id,
                    "subject": a.subject,
                    "predicate": a.predicate,
                    "object": a.object,
                    "display": a.display(),
                    "confidence": a.confidence,
                    "source_evidence_id": a.source_evidence_id,
                    "created_at": a.created_at,
                }
                for a in hits
            ],
        },
    )


async def memory_forget(ctx: Any, envelope: Envelope) -> Envelope:
    provider = getattr(ctx, "memory", None)
    if provider is not None and type(provider).__name__ == "IndependentMemoryProvider":
        from sora.memory.contract import ForgetRequest

        aid = str(envelope.payload.get("assertion_id", ""))
        result = await provider.forget(ForgetRequest(ids=(aid,)))
        return make_conversation_event(
            "memory.state", {"forgotten": result.removed > 0, "assertion_id": aid}
        )
    if ctx.cognition is None:
        return make_error("unavailable", "cognition not initialized")
    aid = str(envelope.payload.get("assertion_id", ""))
    ok = (
        await ctx.runs.forget_memory(aid)
        if ctx.runs is not None
        else await ctx.cognition.forget_assertion(aid)
    )
    return make_conversation_event("memory.state", {"forgotten": ok, "assertion_id": aid})


async def memory_insights(ctx: Any, envelope: Envelope) -> Envelope:
    provider = getattr(ctx, "memory", None)
    if provider is None:
        return make_error("unavailable", "memory provider not initialized")
    limit, error = bounded_int(envelope.payload, "limit", default=20)
    if error is not None:
        return error
    if not hasattr(provider, "insights"):
        return make_error(
            "unavailable", "the current memory provider has no insight surface"
        )
    return make_conversation_event(
        "memory.state", {"insights": await provider.insights(limit)}
    )


async def memory_suppressions(ctx: Any, envelope: Envelope) -> Envelope:
    provider = getattr(ctx, "memory", None)
    if provider is None:
        return make_error("unavailable", "memory provider not initialized")
    action = str(envelope.payload.get("action") or "list")
    if action == "clear":
        suppression_id = str(envelope.payload.get("id") or "")
        if not suppression_id:
            return make_error("invalid_request", "id is required")
        cleared = await provider.clear_suppression(suppression_id)
        return make_conversation_event(
            "memory.state", {"cleared": cleared, "id": suppression_id}
        )
    if action != "list":
        return make_error("invalid_request", f"unknown action: {action}")
    return make_conversation_event(
        "memory.state", {"suppressions": await provider.list_suppressions()}
    )


async def memory_explain(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.cognition is None:
        return make_error("unavailable", "cognition not initialized")
    detail = await ctx.cognition.explain(str(envelope.payload.get("assertion_id", "")))
    return make_conversation_event("memory.state", {"explanation": detail})


async def memory_working(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.cognition is None:
        return make_error("unavailable", "cognition not initialized")
    wm = await ctx.cognition.load_working_memory()
    facts = await ctx.cognition.user_model_facts()
    return make_conversation_event("memory.state", {"working": wm, "user_facts": facts})


async def memory_provider_status(ctx: Any, envelope: Envelope) -> Envelope:
    provider = getattr(ctx, "memory", None)
    if provider is None:
        return make_conversation_event(
            "memory.state",
            {"provider": None, "healthy": False, "items": 0, "events": 0},
        )
    stats = await provider.stats()
    kind = type(provider).__name__
    if kind == "IndependentMemoryProvider":
        graphs = await build_independent_graphs(provider._db_path)
    elif kind == "NativeMemoryProvider":
        graphs = await build_native_graphs(provider._engine)
    else:
        graphs = {}
    return make_conversation_event(
        "memory.state",
        {
            "provider": kind,
            "healthy": bool(await provider.health()),
            "items": stats.items,
            "events": stats.events,
            "by_scope": stats.by_scope,
            "policy": policy_snapshot(),
            "invariants": check_invariants(graphs) if graphs else [],
        },
    )


async def memory_import(ctx: Any, envelope: Envelope) -> Envelope:
    provider = getattr(ctx, "memory", None)
    if provider is None:
        return make_error("unavailable", "memory provider not initialized")
    records = envelope.payload.get("records") or []
    imported = 0
    for record in records:
        if not isinstance(record, dict):
            continue
        item_id = await provider.remember(MemoryCandidate(**record))
        if item_id is not None:
            imported += 1
    return make_conversation_event(
        "memory.state", {"imported": imported, "total": len(records)}
    )


async def memory_candidates(ctx: Any, envelope: Envelope) -> Envelope:
    world = getattr(ctx, "world", None)
    if world is None:
        return make_error("unavailable", "world store not initialized")
    status = str(envelope.payload.get("status") or "candidate")
    if status not in {"candidate", "approved", "rejected", "retracted", "expired"}:
        return make_error("invalid_request", f"unknown status: {status}")
    limit, error = bounded_int(envelope.payload, "limit", default=50)
    if error is not None:
        return error
    offset, error = bounded_int(envelope.payload, "offset", default=1)
    if error is not None:
        return error
    offset = max(0, offset - 1)
    candidates = await world.list_candidates(
        status=status, limit=limit, offset=offset
    )
    total = await world.count_candidates(status=status)
    return make_conversation_event(
        "memory.state",
        {
            "status": status,
            "candidates": candidates,
            "shown": len(candidates),
            "offset": offset,
            "limit": limit,
            "total": total,
            "more": offset + len(candidates) < total,
        },
    )


async def memory_person(ctx: Any, envelope: Envelope) -> Envelope:
    provider = getattr(ctx, "memory", None)
    if provider is None or not hasattr(provider, "person_profile"):
        return make_error("unavailable", "the current memory provider has no person surface")
    person_id = str(envelope.payload.get("person_id") or "").strip()
    if not person_id:
        return make_error("invalid_request", "person_id is required")
    profile = await provider.person_profile(person_id)
    if profile is None:
        return make_error("not_found", "person not found")
    return make_conversation_event("memory.state", {"person": profile})


async def memory_review_candidate(ctx: Any, envelope: Envelope) -> Envelope:
    world = getattr(ctx, "world", None)
    if world is None:
        return make_error("unavailable", "world store not initialized")
    candidate_id = str(envelope.payload.get("candidate_id") or "").strip()
    if not candidate_id:
        return make_error("invalid_request", "candidate_id is required")
    status = str(envelope.payload.get("status") or "")
    if status not in {"approved", "rejected", "retracted"}:
        return make_error(
            "invalid_request", "status must be approved, rejected, or retracted"
        )
    reviewed = await world.review_candidate(
        candidate_id,
        status=status,
        reason=str(envelope.payload.get("reason") or ""),
    )
    if reviewed is None:
        return make_error("not_found", "candidate not found")
    return make_conversation_event(
        "memory.state", {"candidate": reviewed, "status": status}
    )


async def entity_resolve(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.entities is None:
        return make_error("unavailable", "entities not initialized")
    label = str(envelope.payload.get("label", ""))
    etype = str(envelope.payload.get("type", "person"))
    try:
        ent = await ctx.entities.resolve_or_create(label, entity_type=etype)
    except ValueError as exc:
        return make_error("entity_error", str(exc))
    return make_conversation_event("cognition.state", {"entity": ent})


async def attention_get(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.attention is None:
        return make_error("unavailable", "attention not initialized")
    focus = await ctx.attention.get_focus()
    return make_conversation_event("cognition.state", {"attention": focus})


async def metacog_claims(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.metacog is None:
        return make_error("unavailable", "metacognition not initialized")
    # This was the worst of the bare int() sites: `limit` went straight into
    # `LIMIT :lim`, so `{"limit": 1000000000}` asked for every claim ever
    # recorded and `{"limit": "abc"}` raised. Both are now a 4xx-shaped
    # `invalid_request` instead of internal_error / unbounded scan.
    limit, error = bounded_int(envelope.payload, "limit", default=DEFAULT_LIMIT)
    if error is not None:
        return error
    # P-267: a capped list must say what it left out (P-189).
    # P-268: rows and total come from ONE transaction, so they cannot disagree.
    claims, total = await ctx.metacog.claims_page(limit=limit)
    return make_conversation_event(
        "cognition.state",
        {
            "claims": claims,
            "total": total,
            "capped": len(claims) < total,
        },
    )


async def evidence_recent(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.cognition is None:
        return make_error("unavailable", "cognition not initialized")
    cid = str(envelope.payload.get("conversation_id", "")).strip()
    if not cid:
        # Not "everything recent, anywhere": a picker's scope is the
        # conversation on screen, and the unscoped shape sorts the whole
        # ledger. Requiring it keeps this an index range read.
        return make_error("invalid_request", "conversation_id required")
    # This site already validated its input before the shared helper existed --
    # the shape the others are being brought up to. Using the helper now so the
    # ceiling is applied here too: it accepted any integer, including negative.
    limit, error = bounded_int(envelope.payload, "limit", default=8)
    if error is not None:
        return error
    # Citable only: evidence the user forgot stays in the raw ledger for
    # management but must not be pickable as the ground for new work.
    # P-228: ask for one more than we show, so the picker can say whether the list
    # it offers is everything. Same shape as memory.search (P-217).
    items = await ctx.cognition.recent_citable_evidence(conversation_id=cid, limit=limit + 1)
    more = len(items) > limit
    items = items[:limit]
    return make_conversation_event(
        "evidence.recent", {"items": items, "more": more, "shown": len(items)}
    )


async def agreement_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    ags = await ctx.activity.active_agreements()
    return make_conversation_event("agreement.state", {"agreements": ags})


async def agreement_add(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    text_content = str(envelope.payload.get("text", "")).strip()
    if not text_content:
        return make_error("agreement_error", "text required")
    try:
        ag = await ctx.activity.propose_agreement(
            text_content=text_content,
            source=str(envelope.payload.get("source", "user")),
            actor=str(envelope.payload.get("actor", "user")),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
    except ValueError as exc:
        return make_error("agreement_error", str(exc))
    return make_conversation_event("agreement.state", {"agreement": ag})


async def agreement_supersede(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    aid = str(envelope.payload.get("agreement_id", ""))
    new_text = envelope.payload.get("text")
    try:
        res = await ctx.activity.supersede_agreement(
            aid,
            str(new_text) if new_text else None,
            actor=str(envelope.payload.get("actor", "user")),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
    except ValueError as exc:
        return make_error("agreement_error", str(exc))
    return make_conversation_event("agreement.state", res)


async def index_drain(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.indexing is None:
        return make_error("unavailable", "indexing not initialized")
    sid = str(envelope.payload.get("space_id", "assertions-v1"))
    res = await ctx.indexing.drain_outbox(space_id=sid)
    stats = await ctx.indexing.stats(sid)
    return make_conversation_event("index.state", {"drain": res, "stats": stats})


async def index_rebuild(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.indexing is None:
        return make_error("unavailable", "indexing not initialized")
    sid = str(envelope.payload.get("space_id", "assertions-v1"))
    try:
        res = await ctx.indexing.rebuild_index(space_id=sid)
    except ValueError as exc:
        return make_error("index_error", str(exc))
    return make_conversation_event("index.state", {"rebuild": res})


async def index_stats(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.indexing is None:
        return make_error("unavailable", "indexing not initialized")
    sid = str(envelope.payload.get("space_id", "assertions-v1"))
    stats = await ctx.indexing.stats(sid)
    return make_conversation_event("index.state", {"stats": stats})


HANDLERS = {
    CommandType.MEMORY_SEARCH: memory_search,
    CommandType.MEMORY_FORGET: memory_forget,
    CommandType.MEMORY_EXPLAIN: memory_explain,
    CommandType.MEMORY_WORKING: memory_working,
    CommandType.MEMORY_PROVIDER_STATUS: memory_provider_status,
    CommandType.MEMORY_SUPPRESSIONS: memory_suppressions,
    CommandType.MEMORY_INSIGHTS: memory_insights,
    CommandType.MEMORY_IMPORT: memory_import,
    CommandType.MEMORY_CANDIDATES: memory_candidates,
    CommandType.MEMORY_PERSON: memory_person,
    CommandType.MEMORY_REVIEW_CANDIDATE: memory_review_candidate,
    CommandType.ENTITY_RESOLVE: entity_resolve,
    CommandType.ATTENTION_GET: attention_get,
    CommandType.METACOG_CLAIMS: metacog_claims,
    CommandType.EVIDENCE_RECENT: evidence_recent,
    CommandType.AGREEMENT_LIST: agreement_list,
    CommandType.AGREEMENT_ADD: agreement_add,
    CommandType.AGREEMENT_SUPERSEDE: agreement_supersede,
    CommandType.INDEX_DRAIN: index_drain,
    CommandType.INDEX_REBUILD: index_rebuild,
    CommandType.INDEX_STATS: index_stats,
}
