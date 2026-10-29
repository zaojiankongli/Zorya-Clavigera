"""A/B evidence for the hot-path polish points (Sora / 早空).

Run: uv run --project core --directory core python scripts/perf_hotpath_ab.py

Each "before" function is a verbatim copy of the implementation that shipped
before this polish pass, measured against the current one on identical inputs.
Statement counts and byte-equality are exact; timings are indicative and were
taken on a shared developer desktop.

Covered here:

1. Migration runner - the pre-change control flow re-read schema_migrations once
   per migration and set the WAL pragma on a separate pooled checkout.
2. preprocess_chinese - the pre-change version appended to a Python list per
   character; the current one uses str.translate.
3. Fact eligibility - the pre-change body re-derived the query's time-word scope
   once per candidate row; the current one takes it as an argument.

One optimization was measured and rejected: caching the tokenized
subject+object per candidate. It is 1.75x faster when objects repeat but 8%
slower when they do not, which is the common case for a user whose facts have
distinct objects, so it is not in the product.
"""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
import time
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.cognition import retrieval as R  # noqa: E402
from sora.cognition.store import Assertion, preprocess_chinese  # noqa: E402

CJK_START = "\u4e00"
CJK_END = "\u9fff"


class Counter:
    def __init__(self) -> None:
        self.count = 0

    def attach(self, engine) -> None:
        from sqlalchemy import event

        event.listen(engine.sync_engine, "before_cursor_execute", self._bump)

    def _bump(self, *_a, **_k) -> None:
        self.count += 1


async def before_variant(engine) -> list[str]:
    """The pre-change apply_migrations control flow, statement for statement."""
    from sqlalchemy import text

    from sora.store import db as d

    applied: list[str] = []
    static = [(d.INITIAL_MIGRATION_ID, d.INITIAL_SQL), (d.ASSETS_MIGRATION_ID, d.ASSETS_SQL)]
    async with engine.begin() as conn:
        await conn.execute(text("BEGIN IMMEDIATE"))
        await conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "id TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
        )
        existing = {
            row[0] for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
        }
        for migration_id, sql in static:
            if migration_id in existing:
                continue
            for stmt in d._split_statements(sql):
                await conn.execute(text(stmt))
            await conn.execute(
                text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                {"id": migration_id, "ts": d._utc_now()},
            )
            applied.append(migration_id)

        for migration_id, runner in d._numbered_migrations():
            if migration_id in applied:
                continue
            already = {
                row[0]
                for row in (
                    await conn.execute(text("SELECT id FROM schema_migrations"))
                ).all()
            }
            if migration_id not in already:
                await runner(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": migration_id, "ts": d._utc_now()},
                )
                applied.append(migration_id)

    async with engine.connect() as conn:
        await conn.execute(text("PRAGMA journal_mode=WAL"))
    return applied


async def bench_migrations() -> None:
    pin_scratch_root_or_force()
    from sora.store import apply_migrations, create_engine, dispose_engine
    from sora.store.db import MIGRATION_IDS

    tmp = Path(tempfile.mkdtemp(prefix="sora-ab-"))
    print(f"--- migration runner ({len(MIGRATION_IDS)} migrations in the plan) ---", flush=True)

    for label, fn in (("before", before_variant), ("after", apply_migrations)):
        engine = await create_engine(tmp / f"cold-{label}.db")
        counter = Counter()
        counter.attach(engine)
        applied = await fn(engine)
        print(f"cold   {label:<6} stmts={counter.count:>4}  applied={len(applied)}", flush=True)
        await dispose_engine(engine)

    for label, fn in (("before", before_variant), ("after", apply_migrations)):
        path = tmp / f"warm-{label}.db"
        engine = await create_engine(path)
        await apply_migrations(engine)
        counter = Counter()
        counter.attach(engine)
        applied = await fn(engine)
        print(f"warm   {label:<6} stmts={counter.count:>4}  applied={len(applied)}", flush=True)
        await dispose_engine(engine)

    for label, fn in (("before", before_variant), ("after", apply_migrations)):
        path = tmp / f"rep-{label}.db"
        engine = await create_engine(path)
        await apply_migrations(engine)
        counter = Counter()
        counter.attach(engine)
        for _ in range(5):
            await fn(engine)
        print(f"warmx5 {label:<6} stmts={counter.count:>4}", flush=True)
        await dispose_engine(engine)

    shutil.rmtree(tmp, ignore_errors=True)


def before_preprocess(s: str) -> str:
    out: list[str] = []
    for ch in s:
        if CJK_START <= ch <= CJK_END:
            out.append(ch)
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def before_fact_matches(query: str, parsed: R._Query, fact) -> bool:
    """Pre-change body: re-derives the time scope from raw text per fact."""
    status = fact.status
    if R._earliest_query(query):
        if status not in {"active", "superseded"}:
            return False
    elif status != "active":
        return False
    subject, predicate, obj = fact.subject, fact.predicate, R._normalize(fact.object)
    subj = R._normalize(subject)
    scoped = parsed.subject is None or (
        subject == parsed.subject and predicate == parsed.predicate
    )
    object_exact = bool(parsed.anchor) and obj == parsed.anchor
    subject_exact = (
        bool(parsed.anchor) and subj == parsed.anchor and subject not in R._GENERIC_SUBJECTS
    )
    lexical = R._contains_phrase(obj, parsed.anchor) or (
        subject not in R._GENERIC_SUBJECTS and R._contains_phrase(subj, parsed.anchor)
    )
    if parsed.predicate_only:
        return scoped
    if parsed.subject is not None:
        return scoped and object_exact
    return object_exact or subject_exact or lexical


def interleaved(before, after, *, rounds: int, inner: int = 50) -> list[float]:
    """Run before and after alternately so drift hits both equally.

    Reporting a single before-then-after pair is unreliable on a shared desktop:
    the two runs see different background load. Alternating inside the same loop
    and returning the per-round before/after ratio removes most of that.
    """
    for _ in range(3):
        before()
        after()
    ratios: list[float] = []
    for _ in range(rounds):
        started = time.perf_counter()
        for _ in range(inner):
            before()
        b = time.perf_counter() - started
        started = time.perf_counter()
        for _ in range(inner):
            after()
        a = time.perf_counter() - started
        if a > 0:
            ratios.append(b / a)
    ratios.sort()
    return ratios


def timed(label: str, fn, repeat: int) -> float:
    fn()
    best = float("inf")
    for _ in range(3):
        started = time.perf_counter()
        for _ in range(repeat):
            fn()
        best = min(best, (time.perf_counter() - started) * 1000.0 / repeat)
    print(f"{label:<46} {best:9.4f} ms/call  n={repeat}", flush=True)
    return best


def make_facts(count: int, distinct: int) -> list[Assertion]:
    return [
        Assertion(
            id=f"a{i}",
            subject="user",
            predicate="likes",
            object=f"项目{i % distinct}",
            confidence=1.0,
            status="active",
            source_evidence_id=None,
            created_at="2026-09-22T00:00:00+00:00",
            updated_at="2026-09-22T00:00:00+00:00",
        )
        for i in range(count)
    ]


def bench_pure_python() -> list[str]:
    """Measure the pure-Python polish points; return any EXACTNESS failures.

    The module docstring's load-bearing claim is "statement counts and
    byte-equality are exact". Byte-equality was computed here and then only
    printed: a rewrite that changed `preprocess_chinese`'s output would print
    `False` and the member would still exit 0, so the gate would stay green while
    behaviour silently changed. The mismatches are now returned so `main` can
    fail on them. (Statement counts are exact too, but they are the *point* of
    the A/B -- they are expected to differ, so they cannot be asserted.)
    """
    failures: list[str] = []
    print("--- preprocess_chinese ---", flush=True)
    samples = [
        "user:likes=项目17 混合 mixed 文本",
        "我叫什么名字",
        "落脚在哪" * 40,
        "a" * 400,
    ]
    mismatches = [s for s in samples if before_preprocess(s) != preprocess_chinese(s)]
    print(f"byte-identical on {len(samples)} sample shapes: {not mismatches}", flush=True)
    if mismatches:
        for sample in mismatches:
            failures.append(
                "preprocess_chinese changed bytes for "
                f"{sample[:40]!r}: before={before_preprocess(sample)!r}"
                f" after={preprocess_chinese(sample)!r}"
            )
    long_cjk = "这是一个用来测试中文预处理开销的较长句子" * 4
    timed("before (per-character loop)", lambda: before_preprocess(long_cjk), 20000)
    timed("after  (str.translate)", lambda: preprocess_chinese(long_cjk), 20000)
    ratios = interleaved(
        lambda: before_preprocess(long_cjk), lambda: preprocess_chinese(long_cjk), rounds=40
    )
    print(
        f"before/after per round, median {ratios[len(ratios) // 2]:.2f}x "
        f"over {len(ratios)} alternating rounds",
        flush=True,
    )

    print("--- fact eligibility, 200 candidates, time-word query ---", flush=True)
    query = "我以前最早住在哪里"
    parsed = R._parse_query(query)
    scope = R._time_scope(query)
    pool = make_facts(200, 200)
    # The A/B premise is "same answers, less work". `interleaved` only times, so
    # the answers were never compared: a rewrite that changed which facts are
    # eligible would have shown a flattering ratio and stayed green. Compare the
    # two result lists once, directly.
    before_answers = [before_fact_matches(query, parsed, f) for f in pool]
    after_answers = [R._fact_matches_parsed(parsed, scope, f) for f in pool]
    disagreements = [
        i
        for i, (b, a) in enumerate(
            zip(before_answers, after_answers, strict=True)
        )
        if b != a
    ]
    print(
        f"identical eligibility verdicts on {len(pool)} candidates:"
        f" {not disagreements}",
        flush=True,
    )
    if disagreements:
        first = disagreements[0]
        failures.append(
            f"fact eligibility changed on {len(disagreements)}/{len(pool)} candidates;"
            f" first at index {first}: before={before_answers[first]!r}"
            f" after={after_answers[first]!r}"
        )
    ratios = interleaved(
        lambda: [before_fact_matches(query, parsed, f) for f in pool],
        lambda: [R._fact_matches_parsed(parsed, scope, f) for f in pool],
        rounds=40,
    )
    print(
        f"before/after per round, median {ratios[len(ratios) // 2]:.2f}x "
        f"over {len(ratios)} alternating rounds",
        flush=True,
    )
    return failures


async def main() -> int:
    await bench_migrations()
    failures = bench_pure_python()
    if failures:
        print()
        for failure in failures:
            print(f"PERF_HOTPATH_AB_EXACTNESS_FAILED: {failure}", flush=True)
        return 1
    print()
    print(
        "exactness holds: byte-equality and eligibility verdicts unchanged",
        flush=True,
    )
    print("PERF_HOTPATH_AB_OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
