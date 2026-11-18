from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime

HALF_LIFE_DAYS: dict[str, float] = {
    "default": 30.0,
    "fact": 90.0,
    "episode": 60.0,
    "relationship": 180.0,
    "self": 365.0,
    "plan": 7.0,
    "skill": 365.0,
    "emotion": 30.0,
    "social": 90.0,
}

ARCHIVE_THRESHOLD = 0.05

RETENTION_DAYS: dict[str, int] = {
    "public": 365,
    "private": 730,
    "sensitive": 180,
    "never_share": 30,
}


@dataclass(frozen=True, slots=True)
class DecayUpdate:
    id: str
    strength: float
    state: str


def half_life_days(profile: str) -> float:
    return HALF_LIFE_DAYS.get(profile, HALF_LIFE_DAYS["default"])


def age_days(stamp: str | None, now: datetime) -> float:
    if not stamp:
        return 0.0
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return 0.0
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0.0, (now - moment).total_seconds() / 86400.0)


def decayed_strength(strength: float, age: float, half_life: float) -> float:
    if half_life <= 0:
        raise ValueError("half life must be positive")
    return max(0.0, strength) * math.pow(0.5, max(0.0, age) / half_life)


def should_archive(strength: float) -> bool:
    return strength < ARCHIVE_THRESHOLD


def retention_days(privacy: str) -> int:
    return RETENTION_DAYS.get(privacy, RETENTION_DAYS["private"])


def plan_decay(items: list[dict], now: datetime) -> list[DecayUpdate]:
    updates: list[DecayUpdate] = []
    for item in items:
        profile = str(item.get("decay_profile") or "default")
        age = age_days(str(item.get("occurred_at") or item.get("recorded_at") or ""), now)
        current = float(item.get("strength") or 0.0)
        strength = decayed_strength(current, age, half_life_days(profile))
        state = "archived" if should_archive(strength) else "active"
        if strength != current or state != str(item.get("state") or "active"):
            updates.append(
                DecayUpdate(id=str(item["id"]), strength=strength, state=state)
            )
    return updates