"""Is concurrent prompt assembly worth doing? (Measured: no.)

Run: uv run --project core --directory core python scripts/prompt_assembly.py

The reads that build the system prompt - relationship, cognitive snapshot, nickname,
reflections, care preferences, open episodes, recent tool notes - are independent of
each other, so it is tempting to run them with asyncio.gather. This measures both
forms against the same engine.

The result is that gather is ~2.5x SLOWER, because every read goes through the same
aiosqlite connection whose worker thread serialises them; concurrency adds task
overhead without overlapping any I/O. This is recorded as a measured decision so the
same idea is not re-tried.

No Provider is contacted.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.performance import build_performance_metric_report  # noqa: E402
from sora.runtime.context import ContextItem, PromptContextBuilder  # noqa: E402

REPEATS = 15


async def measure_nickname_ab(engine, cognition) -> dict[str, object]:
    """Compare the specialized prompt lookup with the old generic retrieval path."""

    from sora.cognition.ranking import DEFAULT_RANKING_SIGNALS
    from sora.cognition.retrieval import retrieve_assertions

    async def direct() -> None:
        await cognition.prompt_nickname(None)

    async def legacy() -> None:
        await retrieve_assertions(
            engine,
            "我叫什么名字",
            limit=1,
            trace_mode="ephemeral",
            ranking_signals=DEFAULT_RANKING_SIGNALS,
        )

    for _ in range(3):
        await direct()
        await legacy()
    direct_samples: list[float] = []
    legacy_samples: list[float] = []
    for _ in range(REPEATS):
        started = time.perf_counter()
        await direct()
        direct_samples.append((time.perf_counter() - started) * 1000.0)
        started = time.perf_counter()
        await legacy()
        legacy_samples.append((time.perf_counter() - started) * 1000.0)
    direct_median = statistics.median(direct_samples)
    legacy_median = statistics.median(legacy_samples)
    return {
        "repeats": REPEATS,
        "direct_median_ms": direct_median,
        "legacy_median_ms": legacy_median,
        "direct_to_legacy_ratio": (
            direct_median / legacy_median if legacy_median else None
        ),
        "winner": "direct" if direct_median <= legacy_median else "legacy",
        "basis": "same-process SQLite prompt nickname A/B; observation only",
    }


def measure_context_builder() -> dict[str, object]:
    """Measure bounded context selection without touching SQLite or a Provider."""

    items = tuple(
        ContextItem(
            item_id=f"synthetic-{index}",
            kind="synthetic",
            content=f"synthetic context item {index} " + ("x" * 48),
            section=("memory", "reflection", "entities")[index % 3],
            priority=index,
            required=index == 0,
        )
        for index in range(24)
    )
    builder = PromptContextBuilder(max_tokens=256)
    for _ in range(3):
        builder.build("base persona", items)
    samples: list[float] = []
    for _ in range(REPEATS):
        started = time.perf_counter()
        result = builder.build("base persona", items)
        samples.append((time.perf_counter() - started) * 1000.0)
    return {
        "items": len(items),
        "budget_tokens": builder.max_tokens,
        "included_items": len(result.items),
        "dropped_items": len(result.dropped),
        "estimated_tokens": result.estimated_tokens,
        "section_usage": dict(result.section_usage),
        "drop_reasons": [
            {"id": item_id, "reason": reason}
            for item_id, reason in result.drop_reasons
        ],
        "median_ms": statistics.median(samples),
    }


async def main() -> int:
    pin_scratch_root_or_force()
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--json-out",
        type=Path,
        help="optional machine-readable metric report destination",
    )
    args = parser.parse_args()

    from sora.application.conversation import ConversationStore
    from sora.cognition.care_identity import CareStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.episode import EpisodeStore
    from sora.cognition.reflection import ReflectionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-assembly-"))
    engine = await create_engine(tmp / "a.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        cog = CognitionStore(engine)
        committer = CognitiveCommitter(engine)
        relationship = SelfRelationshipStore(engine)
        care = CareStore(engine)
        reflection = ReflectionStore(engine)
        episodes = EpisodeStore(engine)
        evidence_id = await cog.append_evidence(
            content="我叫小策",
            source="prompt_assembly_benchmark",
        )
        await cog.upsert_assertion(
            subject="user",
            predicate="name",
            object="小策",
            source_evidence_id=evidence_id,
        )

        steps = {
            "relationship.prompt_snippet": lambda: relationship.prompt_snippet(),
            "committer.snapshot": lambda: committer.snapshot(),
            "prompt_nickname": lambda: cog.prompt_nickname(None),
            "reflection.list_active": lambda: reflection.list_active(limit=8),
            "care.list_preferences": lambda: care.list_preferences(for_model=True),
            "episodes.list_open": lambda: episodes.list_open(limit=5),
            "recent_tool_evidence": lambda: store.recent_tool_evidence(4),
        }

        async def serial() -> None:
            for fn in steps.values():
                await fn()

        async def concurrent() -> None:
            await asyncio.gather(*(fn() for fn in steps.values()))

        async def timed(fn, n: int = REPEATS) -> float:
            for _ in range(3):
                await fn()
            samples = []
            for _ in range(n):
                started = time.perf_counter()
                await fn()
                samples.append((time.perf_counter() - started) * 1000.0)
            return statistics.median(samples)

        serial_ms = await timed(serial)
        concurrent_ms = await timed(concurrent)
        print(f"seven independent reads, serial:   {serial_ms:7.2f} ms")
        print(f"same seven, asyncio.gather:        {concurrent_ms:7.2f} ms")
        print(f"ratio: {serial_ms / concurrent_ms:.2f}x  "
              f"({'gather wins' if concurrent_ms < serial_ms else 'serial wins'})")
        print()
        print("per-step medians:")
        step_metrics: list[dict[str, object]] = []
        for name, fn in steps.items():
            median_ms = await timed(fn, 9)
            step_metrics.append({"id": name, "median_ms": median_ms})
            print(f"   {name:<28} {median_ms:7.2f} ms")
        print()
        print("Conclusion: keep them serial. One aiosqlite connection serialises the")
        print("reads on its worker thread, so gather only adds task overhead.")
        context_builder_metrics = measure_context_builder()
        nickname_ab = await measure_nickname_ab(engine, cog)
        print(
            "context builder: "
            f"{context_builder_metrics['included_items']}/"
            f"{context_builder_metrics['items']} items selected, "
            f"{context_builder_metrics['median_ms']:.2f} ms median"
        )
        print(
            "nickname lookup A/B: "
            f"direct={nickname_ab['direct_median_ms']:.2f} ms, "
            f"legacy={nickname_ab['legacy_median_ms']:.2f} ms, "
            f"ratio={nickname_ab['direct_to_legacy_ratio']:.2f}x"
        )
        if args.json_out is not None:
            report = build_performance_metric_report(
                "prompt-assembly",
                {
                    "repeats": REPEATS,
                    "units": "milliseconds",
                    "basis": "same-process offline SQLite worker-thread wall clock",
                    "serial_ms": serial_ms,
                    "concurrent_ms": concurrent_ms,
                    "serial_to_concurrent_ratio": (
                        serial_ms / concurrent_ms if concurrent_ms else None
                    ),
                    "winner": "gather" if concurrent_ms < serial_ms else "serial",
                    "steps": step_metrics,
                    "context_builder": context_builder_metrics,
                    "nickname_lookup_ab": nickname_ab,
                },
            )
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"JSON {args.json_out.resolve()}")

        # The script's own conclusion ("keep them serial") is a claim about a
        # same-process RATIO, which AGENTS.md permits asserting -- unlike an
        # absolute millisecond bound, which is banned because it flakes. Without
        # this the member always returned 0 while printing a conclusion nothing
        # checked: if concurrency ever became the faster choice, the printed
        # "Conclusion: keep them serial" would simply be false and stay green.
        #
        # Measured 2026-10-18 over four runs: 0.32, 0.32, 0.44, 0.47 -- the
        # direction is stable, the magnitude is not, so the bound is placed at
        # the direction (serial must win) and not near the observed values.
        ratio = serial_ms / concurrent_ms if concurrent_ms else float("inf")
        if ratio >= 1.0:
            print(
                f"PROMPT_ASSEMBLY_CONCLUSION_STALE: serial/gather = {ratio:.2f}x,"
                " so gather is NOT slower and the printed conclusion (keep them"
                " serial) no longer follows from the measurement"
            )
            return 1
        print(
            f"conclusion holds: serial/gather = {ratio:.2f}x < 1.00"
            " (the reads stay serial)"
        )
        print("PROMPT_ASSEMBLY_OK")
        return 0
    finally:
        await dispose_engine(engine)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
