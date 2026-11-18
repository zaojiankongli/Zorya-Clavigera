from __future__ import annotations

from typing import Any


def stats(items: list[dict[str, Any]], events: list[dict[str, Any]]) -> dict[str, Any]:
    by_scope: dict[str, int] = {}
    by_type: dict[str, int] = {}
    forgotten = 0
    for item in items:
        scope = str(item.get("scope") or "private")
        kind = str(item.get("type") or "fact")
        by_scope[scope] = by_scope.get(scope, 0) + 1
        by_type[kind] = by_type.get(kind, 0) + 1
        if str(item.get("state") or "active") == "forgotten":
            forgotten += 1
    return {
        "items": len(items),
        "events": len(events),
        "by_scope": by_scope,
        "by_type": by_type,
        "forgotten": forgotten,
    }


def trace(traces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": item.get("id"),
            "query": item.get("query"),
            "hits": item.get("hits"),
            "created_at": item.get("created_at"),
        }
        for item in traces
    ]


def replay(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(events, key=lambda item: str(item.get("recorded_at") or ""))