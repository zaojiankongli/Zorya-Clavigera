from __future__ import annotations

from typing import Protocol


class QualityStore(Protocol):
    async def record_quality_metric(self, metric: str, value: float) -> None: ...


async def record_quality(store: QualityStore, metrics: dict[str, float]) -> None:
    for name, value in metrics.items():
        await store.record_quality_metric(name, value)

