"""Producer registry: the life heartbeat's candidate sources (§A1).

Architecture-evolution v2.1: proactive candidate producers were hardcoded
calls inside the heartbeat (run_life_producers + run_care_offer_producer
hand-wired in app.py); M4's remaining work packages add 6-8 more. A producer
declares itself here -- the heartbeat iterates the registry, asks each spec
for its dependencies by name and whether its gate is open, and surfaces the
merged report. Registration is compile-time (ADR §6.3: no runtime plugin
loading); same shape as the face/tool registries.

Handlers keep their existing signatures (``now`` + their declared stores);
the registry does not invent a new calling convention, it centralizes WHO
runs and WHEN.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProducerSpec:
    """One proactive candidate source.

    ``requires`` names CoreContext attributes the handler needs; assembly
    verifies presence once at registration so a missing store fails loudly
    at startup instead of per-tick. ``enabled_when`` is the declarative gate
    (stage thresholds, config switches) evaluated fresh each tick -- a
    closed gate is a normal state, not an error.
    """

    producer_id: str
    handler: Callable[..., Awaitable[Any]]
    requires: tuple[str, ...] = ()
    # Extra deps that MAY be absent (the handler's own None guards apply).
    optional: tuple[str, ...] = ()
    enabled_when: Callable[[], bool] | None = None
    schedule: str = "tick"  # tick | manual (manual = explicit call only)


@dataclass(slots=True)
class ProducerRegistry:
    specs: tuple[ProducerSpec, ...] = field(default=())

    def register(self, spec: ProducerSpec) -> ProducerRegistry:
        if any(s.producer_id == spec.producer_id for s in self.specs):
            raise ValueError(f"producer already registered: {spec.producer_id}")
        return ProducerRegistry(self.specs + (spec,))

    def resolve(
        self, ctx: Any
    ) -> list[tuple[ProducerSpec, dict[str, Any]]]:
        """Gate + dependency resolution for one tick; never raises.

        A closed gate or an absent required store removes the producer from
        this tick silently -- the heartbeat's job list is what varies, not
        its correctness. Duplicate ids were rejected at register.
        """
        out: list[tuple[ProducerSpec, dict[str, Any]]] = []
        for spec in self.specs:
            if spec.schedule != "tick":
                continue
            if spec.enabled_when is not None:
                try:
                    if not spec.enabled_when():
                        continue
                except Exception:  # noqa: BLE001 - gate failure = closed
                    logger.warning(
                        "producer %r gate raised; skipping this tick",
                        spec.producer_id,
                        exc_info=True,
                    )
                    continue
            deps: dict[str, Any] = {}
            missing = [name for name in spec.requires if getattr(ctx, name, None) is None]
            if missing:
                logger.info(
                    "producer %r skipped: missing stores %s",
                    spec.producer_id,
                    ",".join(missing),
                )
                continue
            for name in spec.requires:
                deps[name] = getattr(ctx, name)
            for name in spec.optional:
                deps[name] = getattr(ctx, name, None)
            out.append((spec, deps))
        return out


DEFAULT_PRODUCERS = ProducerRegistry()
