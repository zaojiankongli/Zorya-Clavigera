r"""Performance harness for the Core hot paths (Sora / 早空).

Run:  uv run --project core --directory core python scripts/perf_baseline.py
      uv run --project core --directory core python scripts/perf_baseline.py --json out.json

This measures local, provider-free work only: SQLite migrations, retrieval,
cognitive commit, outbox drain, index rebuild and a full offline conversation
turn. It never contacts a Provider.

Two kinds of number are reported for every scenario:

* ``stmts`` - the number of SQL statements the scenario issues, counted on the
  engine. This is a property of the code, not of the machine, so it is the
  number to compare across revisions and the one to quote in a report.
* ``p50/p95`` - wall-clock milliseconds with the sample count. These are
  indicative only: they were taken on a shared developer desktop and move with
  background load, so the architecture contract's rule applies - no p50/p95
  here is a published performance promise.

The harness is intentionally self-contained: it creates its own temporary data
root and never touches the user's %LOCALAPPDATA%\Sora.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.performance import build_performance_metric_report  # noqa: E402


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[idx]


class StatementCounter:
    """Count every SQL statement the engine executes.

    Attached to the sync engine's before_cursor_execute event, which fires once
    per statement regardless of driver or connection pool state. This makes the
    cost of a code path measurable without depending on machine speed.
    """

    def __init__(self) -> None:
        self.count = 0

    def attach(self, engine) -> None:
        from sqlalchemy import event

        def _count(*_args, **_kwargs) -> None:
            self.count += 1

        event.listen(engine.sync_engine, "before_cursor_execute", _count)

    def attach_all_engines(self) -> None:
        """Catch engines created inside the code under test (e.g. open_store)."""
        from sqlalchemy import event
        from sqlalchemy.engine import Engine

        def _count(*_args, **_kwargs) -> None:
            self.count += 1

        event.listen(Engine, "before_cursor_execute", _count)


class Bench:
    def __init__(self) -> None:
        self.rows: list[dict[str, object]] = []
        self.counter: StatementCounter | None = None

    def count_statements(self, engine) -> None:
        self.counter = StatementCounter()
        self.counter.attach(engine)

    def count_statements_everywhere(self) -> None:
        self.counter = StatementCounter()
        self.counter.attach_all_engines()

    async def measure(
        self, name: str, fn: Callable[[], Awaitable[object]], *, repeat: int, warmup: int = 1
    ) -> None:
        for _ in range(warmup):
            await fn()
        before = self.counter.count if self.counter is not None else None
        samples: list[float] = []
        for _ in range(repeat):
            started = time.perf_counter()
            await fn()
            samples.append((time.perf_counter() - started) * 1000.0)
        stmts = None
        if before is not None and self.counter is not None:
            stmts = round((self.counter.count - before) / repeat, 2)
        row = {
            "name": name,
            "repeat": repeat,
            "stmts": stmts,
            "p50_ms": round(statistics.median(samples), 3),
            "p95_ms": round(_pct(samples, 0.95), 3),
            "min_ms": round(min(samples), 3),
            "max_ms": round(max(samples), 3),
        }
        self.rows.append(row)
        stmt_text = "n/a" if stmts is None else f"{stmts:>6.1f}"
        print(
            f"{name:<34} stmts={stmt_text}  p50={row['p50_ms']:>9.3f}ms  "
            f"p95={row['p95_ms']:>9.3f}ms  n={repeat}",
            flush=True,
        )


async def _fresh_engine(tmp: Path, tag: str):
    from sora.store import apply_migrations, create_engine

    engine = await create_engine(tmp / f"{tag}.db")
    applied = await apply_migrations(engine)
    return engine, applied


async def bench_migrations(bench: Bench, tmp: Path) -> None:
    from sora.store import apply_migrations, create_engine, dispose_engine

    counter = {"n": 0}

    async def once() -> None:
        counter["n"] += 1
        path = tmp / f"mig-{counter['n']}.db"
        engine = await create_engine(path)
        try:
            await apply_migrations(engine)
        finally:
            await dispose_engine(engine)

    bench.count_statements_everywhere()
    await bench.measure("migrations.cold_full", once, repeat=5)

    engine, _ = await _fresh_engine(tmp, "mig-noop")
    bench.count_statements(engine)
    try:
        await bench.measure(
            "migrations.noop_reapply", lambda: apply_migrations(engine), repeat=10
        )
    finally:
        await dispose_engine(engine)


async def _seed(cog, engine, count: int) -> list[str]:
    ids: list[str] = []
    for i in range(count):
        evidence = await cog.append_evidence(content=f"user:likes=item{i}", source="bench")
        assertion = await cog.upsert_assertion(
            subject="user",
            predicate="likes",
            object=f"item{i}",
            source_evidence_id=evidence,
        )
        if assertion is not None:
            ids.append(assertion.id)
    return ids


async def bench_retrieval(bench: Bench, tmp: Path) -> None:
    from sora.cognition.store import CognitionStore
    from sora.store import dispose_engine

    engine, _ = await _fresh_engine(tmp, "retrieval")
    try:
        cog = CognitionStore(engine)
        await _seed(cog, engine, 200)
        bench.count_statements(engine)
        await bench.measure(
            "retrieval.attribute_question",
            lambda: cog.search_active("我叫什么名字", limit=5),
            repeat=20,
        )
        await bench.measure(
            "retrieval.fts_literal",
            lambda: cog.search_active("item17", limit=5),
            repeat=20,
        )
        await bench.measure(
            "retrieval.abstain_unknown",
            lambda: cog.search_active("今天天气怎么样", limit=5),
            repeat=20,
        )
    finally:
        await dispose_engine(engine)


async def bench_upsert(bench: Bench, tmp: Path) -> None:
    from sora.cognition.store import CognitionStore
    from sora.store import dispose_engine

    engine, _ = await _fresh_engine(tmp, "upsert")
    try:
        cog = CognitionStore(engine)
        bench.count_statements(engine)
        counter = {"n": 0}

        async def once() -> None:
            counter["n"] += 1
            await cog.upsert_assertion(
                subject="user",
                predicate="likes",
                object=f"v{counter['n']}",
                source_evidence_id=None,
            )

        await bench.measure("commit.upsert_unsourced", once, repeat=40)
    finally:
        await dispose_engine(engine)


async def bench_outbox(bench: Bench, tmp: Path) -> None:
    from sora.cognition.indexing import EmbeddingIndexStore
    from sora.cognition.store import CognitionStore
    from sora.store import dispose_engine

    engine, _ = await _fresh_engine(tmp, "outbox")
    try:
        cog = CognitionStore(engine)
        index = EmbeddingIndexStore(engine, cognition=cog)
        await index.ensure_space()
        await _seed(cog, engine, 100)

        async def fill() -> None:
            for i in range(50):
                await index.enqueue_upsert(
                    space_id="assertions-v1",
                    target_type="assertion",
                    target_id=f"bench-{i}",
                    vector=None,
                )

        await fill()
        bench.count_statements(engine)
        await bench.measure(
            "index.drain_outbox_50_disabled",
            lambda: index.drain_outbox(limit=50),
            repeat=5,
            warmup=0,
        )
        # Refill so the rebuild scenarios start from a populated outbox again.
        await fill()
        await fill()
        await bench.measure("index.rebuild_100", lambda: index.rebuild_index(), repeat=3, warmup=0)
        await bench.measure("index.stats", lambda: index.stats(), repeat=20)
    finally:
        await dispose_engine(engine)


async def bench_history(bench: Bench, tmp: Path) -> None:
    from sora.application.conversation import ConversationStore
    from sora.store import dispose_engine

    engine, _ = await _fresh_engine(tmp, "history")
    try:
        store = ConversationStore(engine)
        cid = await store.create_conversation()
        bench.count_statements(engine)
        for i in range(200):
            await store.insert_message(
                conversation_id=cid,
                role="user" if i % 2 == 0 else "assistant",
                content=f"message {i}",
            )
        await bench.measure(
            "conversation.history_40",
            lambda: store.history(cid, limit=40, for_model=True),
            repeat=20,
        )
        await bench.measure(
            "conversation.list_conversations", lambda: store.list_conversations(limit=20), repeat=20
        )
    finally:
        await dispose_engine(engine)


async def bench_turn(bench: Bench, tmp: Path) -> None:
    """Full offline turn through RunController: commit + retrieval + stream + finalize."""
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.ports.model import OfflineModel
    from sora.runtime.runs import RunController
    from sora.store import dispose_engine

    engine, _ = await _fresh_engine(tmp, "turn")
    try:
        store = ConversationStore(engine)
        cog = CognitionStore(engine)
        emitted: list[tuple[str, dict]] = []

        async def emit(kind: str, payload: dict) -> None:
            emitted.append((kind, payload))

        controller = RunController(
            store,
            OfflineModel(),
            emit=emit,
            cognition=cog,
            emotion=AppraisalEmotionStore(engine),
            relationship=SelfRelationshipStore(engine),
            committer=CognitiveCommitter(engine),
        )
        cid = await store.create_conversation()
        bench.count_statements(engine)

        async def once() -> None:
            result = await controller.send(conversation_id=cid, text="你好，我今天有点累")
            run_id = result["run_id"]
            for _ in range(200):
                run = await store.get_run(run_id)
                if run is not None and run.status in {"complete", "cancelled", "error"}:
                    return
                await asyncio.sleep(0.01)
            raise TimeoutError("turn did not finish")

        await bench.measure("turn.offline_full", once, repeat=5)
    finally:
        await dispose_engine(engine)


async def bench_open_store(bench: Bench, tmp: Path) -> None:
    from sora.app import open_store
    from sora.store import dispose_engine

    counter = {"n": 0}

    bench.count_statements_everywhere()

    async def once() -> None:
        counter["n"] += 1
        root = tmp / f"store-{counter['n']}"
        _paths, engine, _applied = await open_store(
            data_dir=root / "data", cache_dir=root / "cache"
        )
        await dispose_engine(engine)

    await bench.measure("startup.open_store_cold", once, repeat=3, warmup=0)


async def main() -> int:
    pin_scratch_root_or_force()
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--json",
        "--json-out",
        dest="json_out",
        type=Path,
        help="optional machine-readable metric report destination",
    )
    parser.add_argument("--only", type=str, default="")
    args = parser.parse_args()

    bench = Bench()
    # ignore_cleanup_errors matters on Windows: SQLAlchemy pools the aiosqlite
    # connections, and a pooled connection can still hold turn.db when the
    # interpreter tears the directory down. Without this the cleanup raised
    # PermissionError (WinError 32) and the script exited 1 AFTER printing its
    # results - measured on 3 of 10 runs. A leftover temp directory is harmless;
    # a false failure is not.
    with tempfile.TemporaryDirectory(
        prefix="sora-perf-", ignore_cleanup_errors=True
    ) as raw:
        tmp = Path(raw)
        groups: list[tuple[str, Callable[[Bench, Path], Awaitable[None]]]] = [
            ("migrations", bench_migrations),
            ("retrieval", bench_retrieval),
            ("commit", bench_upsert),
            ("index", bench_outbox),
            ("history", bench_history),
            ("turn", bench_turn),
            ("startup", bench_open_store),
        ]
        for name, fn in groups:
            if args.only and args.only != name:
                continue
            print(f"--- {name} ---", flush=True)
            await fn(bench, tmp)

    print("PERF_BASELINE_OK", flush=True)
    if args.json_out is not None:
        report = build_performance_metric_report(
            "turn-baseline",
            {
                "rows": bench.rows,
                "units": "statements/milliseconds",
                "basis": "same-process offline benchmark",
            },
        )
        # Keep the legacy top-level rows field for local consumers of --json.
        report["rows"] = bench.rows
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"JSON {args.json_out.resolve()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
