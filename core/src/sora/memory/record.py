from __future__ import annotations

from typing import Any

_RECORD_FIELDS: tuple[str, ...] = (
    "id",
    "type",
    "scope",
    "privacy",
    "subject",
    "predicate",
    "object",
    "value",
    "narrative",
    "occurred_at",
    "recorded_at",
    "valid_from",
    "valid_to",
    "source",
    "confidence",
    "strength",
    "version",
    "state",
    "decay_profile",
    "extra",
)


def record_from_row(row: dict[str, Any]) -> dict[str, Any]:
    record = {name: row.get(name) for name in _RECORD_FIELDS}
    record["type"] = str(record.get("type") or "fact")
    record["scope"] = str(record.get("scope") or "private")
    record["privacy"] = str(record.get("privacy") or "private")
    record["state"] = str(record.get("state") or "active")
    record["confidence"] = float(record.get("confidence") or 0.0)
    record["strength"] = float(record.get("strength") or 0.0)
    record["version"] = int(record.get("version") or 1)
    return record


def record_fields() -> tuple[str, ...]:
    return _RECORD_FIELDS