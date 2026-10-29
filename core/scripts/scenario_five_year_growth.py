"""P-94：五年增长模拟 —— 派生层（reflection / link）会不会指数级增长。

Run: uv run --project core --directory core python scripts/scenario_five_year_growth.py
     uv run --project core --directory core python scripts/scenario_five_year_growth.py \
         --days 40 --warmup-days 20 --events-per-day 4
     uv run --project core --directory core python scripts/scenario_five_year_growth.py \
         --no-induction

为什么要有这一片
----------------
retention-capacity-v1 §15 第一条验收：「五年模拟不会产生指数级 reflection/link
增长」。这件事一直**没有东西能验**：P-90 量的是这台机器真实窗口内的形状（新装的
机器看不到五年），这一片是长视野的那一半。

三句必须写在这里的话（不许在 compose doc 里改软）
----------------------------------------------
1. 这一片驱动的是**离线路径**（规则表）。真实模型路径在这里**跑不了**——它需要
   Provider，而这一片的前提就是零 Provider。
2. 模拟**确实建立的是机制**：落库、去重、保留清理在两条路径上是**同一份代码**
   （真实模型路径只换掉「事实从哪来」，换不掉「事实怎么落库、怎么去重、怎么被
   清理」），所以**形状**（每事件派生行数是否随时间抬升）是真实发现；而**每个
   事件派生多少行的绝对数字**是离线规则表的，不是模型的。
   —— 但这句话对**归纳路径**不成立，今天的实现必须说清楚：归纳
   （ReflectionStore.maybe_induct_from_assertions）**没有冷却、也没有每日预算**，
   它走 add_reflection（随机 id），不是带 uuid5 幂等键的 record_candidate_once。
   那里真正兜住形状的是「单次调用每个 predicate 最多一条」与 reflections 的
   保留上限 200。本片把这个读数如实报出来，不替产品圆场。
3. **绝不把「模拟通过」说成「产品已被证明撑得住五年」。** 这里是形状的证据，
   不是产品验收。

这个脚本怎么量
--------------
时间线上每一天，每一件事都走**真实路径**（runtime/runs.py 的同一条）：
CognitionStore.append_evidence → extract_user_assertions（规则表）→
CognitionStore.upsert_assertion（去重）→ ReflectionStore.maybe_induct_from_assertions
（归纳）→ RetentionStore.apply_retention（保留清理，和开机时同一条）。
一天结束之后，脚本把当天写下的行**盖上这一天的日期**——这是唯一被模拟的东西：
这些 store 直接读 datetime.now(UTC)，没有可注入的时钟（sora.ports.clock 只给
life 路径用），而五年模拟没法让真实时钟走五年。**代码路径是真的，只有时间戳
是脚本钉的。**

时间线放在真实时钟**之后**（从明天开始往后推），因为保留策略的年龄规则拿真实
时钟做截止（now - keep_days）：时间线若横跨真实时钟的过去，第一天就会把全部
行按年龄归档，读数会失真；放在之后则年龄规则不会误伤，而**容量上限**
（reflections 200 行）这条真正卡住活动面的规则照常触发。

判定
----
把时间线（去掉预热段）切成若干 epoch，每个 epoch 报「每事件派生多少行」。
判定是：末个 epoch 的比值没有比首个 epoch 抬升（容差 1.25），且各 epoch 的
比值 max/min ≤ 1.5（没有哪个 epoch 炸掉）。**预热段不参与判定**，因为那里是
「产品在认识这个人」——事实词表正在成形，不是增长；预热段自己的读数照样打印，
不藏。

落点：FIVE_YEAR_GROWTH_OK（比值没有抬升）或 FIVE_YEAR_GROWTH_EXPLICIT（抬升了）。

两个刻度
----------
- 默认：归纳照常跑。
- --no-induction：跳过归纳那一步。两次读数一比，就知道**归纳路径在派生层里占多大
  一块**——而这条命令（reflection.induct）**今天没有人自动调** ✓，所以生产里的形状
  **根本不含它** ✓；它要是哪天被排进日程，它会加多少行，这里量得出来 ✓。

临时目录
--------
这个脚本自己建、自己删临时目录 ✓，删不掉就**喊出来** ✓（非零退出 ✓）——
house pattern 里那个 ignore_cleanup_errors=True 会把失败吞掉 ✓，目录就留在工作树里
✓，而那正是 tests/test_temp_root.py 拦的东西 ✓（本机的 pin 退不出去 ✓，P-12 ✓，
所以「外面」就是 core/ ✓）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.scratch import pin_scratch_root_or_force  # noqa: E402

pin_scratch_root_or_force(ROOT.parent)

from sora.cognition.encoding import (  # noqa: E402
    extract_user_assertions,
    extract_user_retractions,
)
from sora.cognition.extractors import RULE_CONFIDENCE  # noqa: E402
from sora.cognition.reflection import ReflectionStore, RetentionStore  # noqa: E402
from sora.cognition.salience import importance_signal_from_fields  # noqa: E402
from sora.cognition.store import CognitionStore  # noqa: E402
from sora.store import apply_migrations, create_engine  # noqa: E402

# The simulated user's vocabulary. Multi-valued predicates accumulate objects side
# by side; single-valued ones are revised, so the old row is superseded and the
# new one takes its place. The pools are finite on purpose: a real person's
# vocabulary saturates, and that saturation is the whole point of the five-year
# shape -- a script that invented a brand-new fact every event would be measuring
# its own imagination instead of the product's growth.
_MULTI_POOLS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("likes", "我喜欢{obj}", ("猫", "摄影", "纪录片", "咖啡", "徒步", "爵士乐", "旧书", "面包",
                              "雨天", "手冲", "黑胶", "园艺", "爬山", "动画",
                              "手账", "陶艺", "脱口秀", "播客", "露营", "推理")),
    ("dislikes", "我讨厌{obj}", ("加班", "苦瓜", "排队", "快递", "早会", "扫雷")),
    ("has_pet", "我养了一只{obj}", ("狗", "龟", "仓鼠", "金鱼", "猫")),
    ("possession", "我有一台{obj}", ("自行车", "相机", "吉他", "帐篷", "望远镜", "缝纫机")),
    ("sensitive_to", "我对{obj}敏感", ("噪音", "花粉", "乳糖", "烟味", "强光")),
)

_SINGLE_POOLS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("lives_in", "我住在{obj}", ("杭州", "上海", "北京", "南京")),
    ("routine", "我平时一般{obj}", ("早起", "晚起", "跑步", "冥想")),
    ("works_as", "我做{obj}的工作", ("数据方向", "产品", "编辑", "客服")),
    ("skill", "我{obj}挺在行", ("做饭", "画画", "修东西", "讲故事")),
    ("team", "我带的团队有{obj}", ("五个人", "十几个人", "三个人", "八个人")),
    ("likes_season", "我喜欢的季节是{obj}", ("秋天", "冬天", "春天", "夏天")),
    ("name", "我叫{obj}", ("阿策", "小策", "阿澈")),
    ("name_avoid", "别叫我{obj}", ("胖子", "老板", "同志")),
)

# Turns that carry no fact at all. They exist so the ratio is measured against a
# stream that includes the ordinary case, not only against statements.
_CHATTER: tuple[str, ...] = (
    "今天天气不错",
    "我有点累",
    "我们聊聊吧",
    "谢谢你陪我",
    "晚安",
    "这个我知道",
    "随便说说",
    "外面在下雨",
)

# The derived layer, counted per kind. "link" is assertion_sources -- the
# assertion-to-evidence link table, which is the layer §15 names. "reflection" is
# the insight table. The rest are the derived index and the importance rows.
_DERIVED_TABLES: tuple[tuple[str, str], ...] = (
    ("assertions", "断言"),
    ("assertion_sources", "链接"),
    ("reflections", "洞见"),
    ("assertion_salience", "显著度"),
    ("assertion_search", "检索索引"),
)

# Tables whose timestamps are stamped into the simulated day, and the columns
# that carry the time.
_STAMP_TABLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("evidence_events", ("recorded_at",)),
    ("assertions", ("created_at", "updated_at")),
    ("assertion_sources", ("created_at",)),
    ("reflections", ("created_at",)),
    ("assertion_salience", ("created_at",)),
)

_CONVERSATION_ID = "five-year-growth-simulation"

#: How much the per-event derived cost may rise between the first and the last
#: measured epoch before the shape counts as exponential.
_RATIO_TOLERANCE = 1.25
#: How much the worst epoch may exceed the best one.
_SPREAD_LIMIT = 1.5


def passed(step: str, semantic: str) -> None:
    print(f"PASS {step}: {semantic}")


def check(step: str, semantic: str, condition: bool, detail: str = "") -> None:
    """Abort the run: a failed check means the measurement itself is broken."""
    if not condition:
        print(f"FAIL {step}: {semantic}")
        if detail:
            print(f"     {detail}")
        raise SystemExit(1)
    passed(step, semantic)


def verdict(step: str, semantic: str, condition: bool, detail: str = "") -> bool:
    """Report a reading without aborting: the shape is a result, not a crash."""
    if condition:
        passed(step, semantic)
    else:
        print(f"FAIL {step}: {semantic}")
        if detail:
            print(f"     {detail}")
    return condition


@dataclass(slots=True)
class _Fact:
    predicate: str
    object: str
    sentence: str
    multi: bool


@dataclass(slots=True)
class _Epoch:
    index: int
    first_day: int
    last_day: int
    events: int = 0
    derived: dict[str, int] = field(default_factory=dict)
    induced: int = 0
    archived: int = 0
    live_reflections: int = 0

    @property
    def derived_total(self) -> int:
        return sum(self.derived.values())

    @property
    def ratio(self) -> float:
        return self.derived_total / self.events if self.events else 0.0


class _Timeline:
    """The event stream: what the simulated user says on each turn.

    New facts are drawn round-robin over the pools, so every predicate reaches
    "mentioned twice" early -- that is what makes it qualify for induction --
    and the pools drain in a predictable order. The chance of a new fact halves
    every 180 days: a person's vocabulary forms quickly at first and then
    trickles.
    """

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self._pools: list[tuple[str, str, tuple[str, ...], bool]] = [
            (predicate, template, objects, True)
            for predicate, template, objects in _MULTI_POOLS
        ] + [
            (predicate, template, objects, False)
            for predicate, template, objects in _SINGLE_POOLS
        ]
        self._introduced: list[_Fact] = []
        self._current: dict[str, _Fact] = {}
        self._queue: list[_Fact] = []
        self._refill_queue()

    def _refill_queue(self) -> None:
        """Rebuild the round-robin so the next facts spread over all predicates."""
        if self._queue:
            return
        buckets: list[list[_Fact]] = []
        for predicate, template, objects, multi in self._pools:
            bucket = [
                _Fact(predicate, obj, template.format(obj=obj), multi)
                for obj in objects
                if not any(
                    f.predicate == predicate and f.object == obj for f in self._introduced
                )
            ]
            if bucket:
                buckets.append(bucket)
        if not buckets:
            return
        depth = max(len(bucket) for bucket in buckets)
        for i in range(depth):
            for bucket in buckets:
                if i < len(bucket):
                    self._queue.append(bucket[i])

    def _new_fact(self) -> _Fact | None:
        self._refill_queue()
        if not self._queue:
            return None
        fact = self._queue.pop(0)
        self._introduced.append(fact)
        if not fact.multi:
            self._current[fact.predicate] = fact
        return fact

    def _revise(self) -> _Fact | None:
        """Change a single-valued slot: the old row is superseded, a new one lands."""
        choices = [
            (predicate, template, objects)
            for predicate, template, objects, multi in self._pools
            if not multi and predicate in self._current
        ]
        if not choices:
            return None
        predicate, template, objects = choices[self._rng.randrange(len(choices))]
        current = self._current[predicate]
        others = [obj for obj in objects if obj != current.object]
        if not others:
            return None
        chosen = others[self._rng.randrange(len(others))]
        fact = _Fact(predicate, chosen, template.format(obj=chosen), False)
        self._current[predicate] = fact
        return fact

    def _repeat(self) -> _Fact | None:
        if self._introduced:
            return self._introduced[self._rng.randrange(len(self._introduced))]
        return None

    def next_sentence(self, day: int) -> str:
        p_new = 0.30 * (0.5 ** (day / 180.0))
        roll = self._rng.random()
        if roll < p_new:
            fact = self._new_fact()
            if fact is not None:
                return fact.sentence
        elif roll < p_new + 0.06:
            fact = self._revise()
            if fact is not None:
                return fact.sentence
        elif roll < 0.92:
            fact = self._repeat()
            if fact is not None:
                return fact.sentence
        return _CHATTER[self._rng.randrange(len(_CHATTER))]


async def _totals(engine) -> dict[str, int]:
    """Row counts per derived table, plus the live reflection count."""
    out: dict[str, int] = {}
    async with engine.connect() as conn:
        for table, _label in _DERIVED_TABLES:
            out[table] = int(
                (await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar_one()
            )
        out["evidence_events"] = int(
            (await conn.execute(text("SELECT COUNT(*) FROM evidence_events"))).scalar_one()
        )
        out["live_reflections"] = int(
            (
                await conn.execute(
                    text("SELECT COUNT(*) FROM reflections WHERE status = 'active'")
                )
            ).scalar_one()
        )
    return out


async def _rowid_marks(engine) -> dict[str, int]:
    """Where each stamped table ends before a day starts."""
    marks: dict[str, int] = {}
    async with engine.connect() as conn:
        for table, _cols in _STAMP_TABLES:
            marks[table] = int(
                (
                    await conn.execute(
                        text(f"SELECT COALESCE(MAX(rowid), 0) FROM {table}")
                    )
                ).scalar_one()
            )
    return marks


async def _stamp_day(engine, stamp: str, marks: dict[str, int]) -> None:
    """Write the simulated day onto the rows that day produced.

    This is the one thing the simulation owns: the stores read the real wall
    clock, and a five-year run cannot move it. The rows are stamped AFTER the
    day's writes and BEFORE the retention run, so the age rule and the
    oldest-first archive order both see a consistent timeline.
    """
    async with engine.begin() as conn:
        for table, cols in _STAMP_TABLES:
            sets = ", ".join(f"{col} = :stamp" for col in cols)
            await conn.execute(
                text(f"UPDATE {table} SET {sets} WHERE rowid > :mark"),
                {"stamp": stamp, "mark": marks[table]},
            )


def _remove_scratch(path: Path) -> bool:
    """Remove the scratch tree, and say so when it cannot.

    The house pattern -- TemporaryDirectory(..., ignore_cleanup_errors=True)
    -- HIDES a failed removal. On Windows the database file stays locked
    until the aiosqlite thread finishes closing it; the removal is swallowed
    and the directory is left sitting in the worktree, which is exactly what
    tests/test_temp_root.py fails on. On this machine the scratch pin cannot
    redirect outside the repository (P-12), so the litter lands in the tree
    the gate watches.

    So the removal is explicit, retried, and LOUD when it fails.
    """
    for attempt in range(6):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return True
        time.sleep(0.25 * (attempt + 1))
    return not path.exists()


def _split_days(total: int, parts: int) -> list[tuple[int, int]]:
    base = total // parts
    spans: list[tuple[int, int]] = []
    cursor = 0
    for i in range(parts):
        size = base + (1 if i < total % parts else 0)
        spans.append((cursor, cursor + size))
        cursor += size
    return spans


async def run(
    args: argparse.Namespace, db_path: Path, start: datetime
) -> dict[str, object]:
    engine = await create_engine(db_path)
    await apply_migrations(engine)
    cognition = CognitionStore(engine)
    reflection = ReflectionStore(engine)
    retention = RetentionStore(engine)
    await retention.ensure_defaults()

    rng = random.Random(args.seed)
    timeline = _Timeline(rng)

    # The vocabulary self-check: every pool entry must extract to the predicate
    # and object it claims. A typo in the data would otherwise look like a
    # product reading ("this predicate never qualifies") instead of a typo.
    for predicate, template, objects in _MULTI_POOLS + _SINGLE_POOLS:
        for obj in objects:
            sentence = template.format(obj=obj)
            got = extract_user_assertions(sentence)
            check(
                "vocab",
                f"词表与规则表对齐：{sentence} -> {predicate}/{obj}",
                len(got) == 1
                and got[0]["predicate"] == predicate
                and got[0]["object"] == obj,
                f"got={got}",
            )

    total_days = args.days
    warmup = min(args.warmup_days, max(total_days - args.epochs, 0))
    measured_days = total_days - warmup
    epochs = [
        _Epoch(index=i + 1, first_day=warmup + a, last_day=warmup + b)
        for i, (a, b) in enumerate(_split_days(measured_days, args.epochs))
    ]

    started = time.perf_counter()
    warmup_events = 0
    epoch_index = 0
    epoch = epochs[0]
    before = await _totals(engine)
    for day in range(total_days):
        day_dt = start + timedelta(days=day)
        stamp = day_dt.isoformat()
        if day == epoch.first_day:
            # The epoch's baseline: everything the warm-up wrote is excluded.
            before = await _totals(engine)
        marks = await _rowid_marks(engine)
        for _ in range(args.events_per_day):
            sentence = timeline.next_sentence(day)
            async with engine.begin() as conn:
                evidence_id = await cognition.append_evidence(
                    content=sentence,
                    source="conversation.send",
                    kind="user_turn",
                    conversation_id=_CONVERSATION_ID,
                    occurred_at=stamp,
                    _conn=conn,
                )
                for item in extract_user_retractions(sentence):
                    await cognition.retract_assertion(
                        subject=str(item["subject"]),
                        predicate=str(item["predicate"]),
                        object=str(item["object"]),
                        source_evidence_id=evidence_id,
                        _conn=conn,
                    )
                for item in extract_user_assertions(sentence):
                    await cognition.upsert_assertion(
                        subject=str(item["subject"]),
                        predicate=str(item["predicate"]),
                        object=str(item["object"]),
                        source_evidence_id=evidence_id,
                        confidence=RULE_CONFIDENCE,
                        importance=importance_signal_from_fields(item),
                        _conn=conn,
                    )
            if day < warmup:
                warmup_events += 1
            else:
                epoch.events += 1
        created: list[dict[str, object]] = []
        if not args.no_induction:
            created = await reflection.maybe_induct_from_assertions()
        await _stamp_day(engine, stamp, marks)
        actions = await retention.apply_retention()
        if day < warmup:
            continue
        epoch.induced += len(created)
        epoch.archived += sum(
            int(a.get("count", 0))
            for a in actions
            if a.get("policy") == "reflections" and a.get("action") == "archive"
        )
        if day + 1 == epoch.last_day:
            after = await _totals(engine)
            epoch.derived = {t: after[t] - before[t] for t, _l in _DERIVED_TABLES}
            epoch.live_reflections = after["live_reflections"]
            epoch_index += 1
            if epoch_index < len(epochs):
                epoch = epochs[epoch_index]
    elapsed = time.perf_counter() - started

    report: dict[str, object] = {
        "days": total_days,
        "warmup_days": warmup,
        "measured_days": measured_days,
        "warmup_events": warmup_events,
        "events_per_day": args.events_per_day,
        "induction": not args.no_induction,
        "start": start.isoformat(),
        "elapsed_s": round(elapsed, 2),
        "epochs": [
            {
                "index": e.index,
                "first_day": e.first_day,
                "last_day": e.last_day,
                "events": e.events,
                "derived": e.derived,
                "derived_total": e.derived_total,
                "ratio": round(e.ratio, 4),
                "induced": e.induced,
                "archived": e.archived,
                "live_reflections": e.live_reflections,
            }
            for e in epochs
        ],
    }
    report["totals"] = await _totals(engine)
    await engine.dispose()
    return report


def _print_report(report: dict[str, object], start: datetime) -> None:
    epochs = report["epochs"]
    totals = report["totals"]
    print("")
    print("=== P-94 五年增长模拟：逐 epoch 读数 ===")
    print(
        f"时间线 {start.date()} 起，{report['days']} 天"
        f"（预热 {report['warmup_days']} 天，计入判定 {report['measured_days']} 天）"
    )
    print(
        f"事件：预热段 {report['warmup_events']} 件，"
        f"计入判定 {sum(int(e['events']) for e in epochs)} 件"
        f"（每天 {report['events_per_day']} 件）"
    )
    print(f"墙钟：{report['elapsed_s']} 秒")
    print("")
    print("epoch  天区间                事件   派生   断言   链接   洞见  显著度  索引   每事件")
    for e in epochs:
        d = e["derived"]
        first = start + timedelta(days=int(e["first_day"]))
        last = start + timedelta(days=int(e["last_day"]) - 1)
        print(
            f"{e['index']:>5}  {first.date()}~{last.date()}  "
            f"{e['events']:>6}  {e['derived_total']:>6}  "
            f"{d.get('assertions', 0):>5}  {d.get('assertion_sources', 0):>5}  "
            f"{d.get('reflections', 0):>5}  {d.get('assertion_salience', 0):>5}  "
            f"{d.get('assertion_search', 0):>5}  {e['ratio']:>7.3f}"
        )
    print("")
    print(
        f"全库行数：断言 {totals['assertions']}，链接 {totals['assertion_sources']}，"
        f"洞见 {totals['reflections']}（活动 {totals['live_reflections']}），"
        f"显著度 {totals['assertion_salience']}，索引 {totals['assertion_search']}，"
        f"原始证据 {totals['evidence_events']}"
    )
    print("")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P-94 five-year growth simulation")
    parser.add_argument("--days", type=int, default=1826, help="simulated days (default 1826)")
    parser.add_argument(
        "--warmup-days",
        type=int,
        default=30,
        help="days excluded from the verdict (the vocabulary forms there)",
    )
    parser.add_argument("--events-per-day", type=int, default=6)
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20261022)
    parser.add_argument(
        "--start",
        type=str,
        default="",
        help=(
            "first simulated day (ISO). Default: tomorrow, so the retention age rule"
            " cannot misfire."
        ),
    )
    parser.add_argument(
        "--no-induction",
        action="store_true",
        help="skip the induction step, to measure what it would add if it ran",
    )
    parser.add_argument(
        "--json-out",
        type=str,
        default="",
        help=(
            "write the report as JSON here. The path must be writable by THIS"
            " process: on this machine the sandbox refuses writes outside the"
            " repository for a child process (P-12), so a path under the"
            " worktree is the one that works."
        ),
    )
    args = parser.parse_args(argv)

    if args.start:
        start = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
    else:
        now = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
        start = now + timedelta(days=1)

    scratch = Path(tempfile.mkdtemp(prefix="sora-five-year-"))
    removed = True
    try:
        report = asyncio.run(run(args, scratch / "five-year.db", start))
    finally:
        removed = _remove_scratch(scratch)

    _print_report(report, start)
    epochs = report["epochs"]
    ratios = [float(e["ratio"]) for e in epochs if int(e["events"]) > 0]
    if not ratios:
        print("FAIL shape: 没有可比的事件", file=sys.stderr)
        print("FIVE_YEAR_GROWTH_EXPLICIT")
        return 1
    ratio_first = ratios[0]
    ratio_last = ratios[-1]
    spread = max(ratios) / min(ratios)
    print(
        f"每事件派生行数：首 epoch {ratio_first:.3f} -> 末 epoch {ratio_last:.3f}"
        f"（容差 {_RATIO_TOLERANCE}），各 epoch max/min = {spread:.3f}"
        f"（上限 {_SPREAD_LIMIT}）"
    )
    shape_ok = verdict(
        "shape",
        "末 epoch 的每事件派生行数没有比首 epoch 抬升",
        ratio_last <= ratio_first * _RATIO_TOLERANCE,
        f"{ratio_first:.4f} -> {ratio_last:.4f}",
    )
    spread_ok = verdict(
        "spread",
        "没有任何一个 epoch 的每事件派生行数炸掉",
        spread <= _SPREAD_LIMIT,
        f"max/min = {spread:.4f}",
    )
    if args.json_out:
        # Before the marker and guarded: a report that cannot be written must
        # never swallow the reading, and the marker is the last line.
        try:
            Path(args.json_out).write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            print(f"FAIL report: 报告写不出来：{exc}", file=sys.stderr)
    if not removed:
        print(f"FAIL cleanup: 临时目录没有清掉：{scratch}", file=sys.stderr)
    if shape_ok and spread_ok:
        print("FIVE_YEAR_GROWTH_OK")
        return 0 if removed else 1
    print("FIVE_YEAR_GROWTH_EXPLICIT")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
