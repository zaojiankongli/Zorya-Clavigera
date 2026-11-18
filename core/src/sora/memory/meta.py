from __future__ import annotations

from typing import Any, Protocol


class QualityStore(Protocol):
    async def record_quality_metric(self, metric: str, value: float) -> None: ...


async def record_quality(store: QualityStore, metrics: dict[str, float]) -> None:
    for name, value in metrics.items():
        await store.record_quality_metric(name, value)


def quality_snapshot(stats: Any) -> dict[str, float]:
    return {
        "items": float(stats.items),
        "events": float(stats.events),
        "forgotten": float(stats.forgotten),
    }