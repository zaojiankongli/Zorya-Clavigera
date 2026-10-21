"""机器到底存了多少，增长多快，哪些能安全清（retention §4/§13）。

retention-capacity-v1 §4：

    设置页基于真实数据展示：
    - 当前年化增长。
    - 一年和五年预测区间。
    - SQLite、对象、资源、缓存、日志分别占用。
    - 哪些数据可以安全清理。
    预测不是承诺；数据模式变化后重新计算。

§13 把这套读数的 API 写成 estimate_growth(window)、get_storage_breakdown()、
evaluate_retention(now)、preview_expiry(policy)。

这一片之前**这些一个都没有** ✓——所以「跑几年会不会撑爆」**没人能回答** ✓，
而 §15 的验收「五年模拟不会产生指数级 reflection/link 增长」**没有一件能验** ✓。

这一片只**量** ✓，**不删任何东西** ✓：

- 占用是**真实的字节** ✓（目录走一遍 ✓ + 数据库文件 ✓）；
- 增长是**真实的行率** ✓（窗口内每天的行数 ✓）→ **一年／五年的预测区间** ✓
  （取窗口内每天计数的分位 ✓，**不是一个数** ✓——§4 说「预测不是承诺」 ✓）；
- 「哪些能安全清」是**保留策略自己算出来的那批行** ✓（**和真正清理时同一套算术** ✓——
  一个 helper ✓，**预览与动作不能各算各的** ✓）。

**量不到的就说量不到** ✓：§4 列了八个字段 ✓，这一片只报**能真的量出来**的那些 ✓，
**其余的留空并写明为什么** ✓（**不编一个数出来** ✓）。
"""

from __future__ import annotations

import math
import shutil
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.reflection import RetentionStore
from sora.config import AppPaths
from sora.ports.clock import Clock, SystemClock
from sora.store.objects import ObjectStoreError, object_path_for

#: The tables that grow with what happens, and the column that says when.
#: The column is named per table because they differ: `events` and
#: `evidence_events` say `occurred_at`, `observations` says `captured_at`,
#: `episodes` says `started_at`.
_GROWING_TABLES: tuple[tuple[str, str], ...] = (
    ("messages", "created_at"),
    ("events", "occurred_at"),
    ("interaction_evidence", "created_at"),
    ("evidence_events", "occurred_at"),
    ("assertions", "created_at"),
    ("episodes", "started_at"),
    ("reflections", "created_at"),
    ("life_day_events", "created_at"),
)

#: The rows a day produces (§4: daily_event_count): what actually happened,
#: not the nodes derived from it.
_EVENT_TABLES: tuple[tuple[str, str], ...] = (
    ("messages", "created_at"),
    ("events", "occurred_at"),
)

#: The nodes derived from those events (§2: 派生或主观状态).
_DERIVED_TABLES: tuple[tuple[str, str], ...] = (
    ("assertions", "created_at"),
    ("episodes", "started_at"),
    ("reflections", "created_at"),
    ("life_day_events", "created_at"),
)

#: One year and five years, in days (365 and 365*5).
_YEAR_DAYS = 365
_FIVE_YEARS_DAYS = 365 * 5


def _file_bytes(path: Path) -> int:
    """A file's size, or 0 when it is not there."""

    try:
        return int(path.stat().st_size)
    except OSError:
        return 0


def _dir_bytes(path: Path) -> int:
    """Every file under a directory, counted once.

    The point is the real number on disk, so the walk is the measurement --
    no estimate, and no table that could disagree with the files.
    """

    total = 0
    try:
        for entry in path.rglob("*"):
            try:
                if entry.is_file():
                    total += int(entry.stat().st_size)
            except OSError:
                # A file that vanished mid-walk is not a failure of the
                # reading; it just is not there any more.
                continue
    except OSError:
        return total
    return total


def _free_space(path: Path) -> tuple[int, int]:
    """How much room is left on the volume a directory lives on.

    Zero and zero when the platform will not say (the reading is skipped,
    not invented).
    """

    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return (0, 0)
    return (int(usage.free), int(usage.total))


def _percentile(values: list[int], fraction: float) -> int:
    """The nearest-rank percentile of a list (no interpolation, no numpy).

    Nearest-rank because the forecast is a BAND over what actually
    happened: an interpolated percentile would be a number nobody measured.
    The rank is ceil(fraction * n), so p50 of four values is the second one
    (not the average of the middle two, which nobody observed).
    """

    if not values:
        return 0
    ordered = sorted(values)
    rank = math.ceil(fraction * len(ordered))
    index = max(0, min(rank - 1, len(ordered) - 1))
    return int(ordered[index])


@dataclass(frozen=True, slots=True)
class StorageBreakdown:
    """The real bytes, by category (retention §4)."""

    sqlite_bytes: int
    wal_bytes: int
    objects_bytes: int
    resources_bytes: int
    cache_bytes: int
    logs_bytes: int
    backups_bytes: int
    staging_bytes: int
    #: The volume the data root lives on: how much room is LEFT and how much
    #: it has. "Will the disk fill up" is the question a capacity read that
    #: only counts bytes cannot answer (retention §4).
    disk_free_bytes: int
    disk_total_bytes: int

    @property
    def total_bytes(self) -> int:
        return (
            self.sqlite_bytes
            + self.wal_bytes
            + self.objects_bytes
            + self.resources_bytes
            + self.cache_bytes
            + self.logs_bytes
            + self.backups_bytes
            + self.staging_bytes
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "sqlite_bytes": self.sqlite_bytes,
            "wal_bytes": self.wal_bytes,
            "objects_bytes": self.objects_bytes,
            "resources_bytes": self.resources_bytes,
            "cache_bytes": self.cache_bytes,
            "logs_bytes": self.logs_bytes,
            "backups_bytes": self.backups_bytes,
            "staging_bytes": self.staging_bytes,
            "disk_free_bytes": self.disk_free_bytes,
            "disk_total_bytes": self.disk_total_bytes,
            "total_bytes": self.total_bytes,
        }


@dataclass(frozen=True, slots=True)
class GrowthEstimate:
    """How fast the store grows, measured over a real window (§4).

    A forecast is a forecast: §4 says "预测不是承诺", so the numbers here are
    a band over what actually happened, not a line fitted to it. Every field
    says where it came from.
    """

    window_days: int
    measured_from: str
    measured_to: str
    days_measured: int
    daily_events_low: int
    daily_events_mid: int
    daily_events_high: int
    daily_rows_low: int
    daily_rows_mid: int
    daily_rows_high: int
    #: The MEAN, next to the band. The band is percentiles (low/mid/high are
    #: p10/p50/p90 of the same quantity, so they always order), while the
    #: mean is what "how much does it grow per day" actually means -- a mostly
    #: quiet install has a median of zero and a mean of one.
    daily_events_mean: float
    daily_rows_mean: float
    daily_bytes_mean: float
    bytes_per_row: float
    daily_bytes_low: int
    daily_bytes_mid: int
    daily_bytes_high: int
    one_year_bytes_low: int
    one_year_bytes_high: int
    five_year_bytes_low: int
    five_year_bytes_high: int
    source_rows: int
    derived_rows: int
    derived_node_ratio: float
    #: The SHAPE of the growth (retention §15: "五年模拟不会产生指数级
    #: reflection/link 增长"). The derived rows per event, first half of the
    #: window against the second half: if the ratio does not rise, the
    #: derived nodes grow WITH the events (linear), not faster than them.
    #: Measured, not simulated -- and the numbers behind the verdict are in
    #: the payload so the reader can judge the noise.
    derived_ratio_first: float | None
    derived_ratio_second: float | None
    derived_ratio_growth: float | None
    derived_events_first: int
    derived_events_second: int
    derived_shape: str
    asset_bytes: int
    audio_bytes: int
    image_bytes: int
    #: The saved audio, in MINUTES (retention §4: saved_audio_minutes). Read
    #: from the WAV headers of the objects that can be read back; the ones
    #: that cannot (a sealed vault) are reported separately rather than
    #: counted as zero minutes.
    saved_audio_minutes: float
    #: What could NOT be measured, and why (§4 asks for it; a number that
    #: was invented would be worse than an absent one).
    not_measured: dict[str, str]

    def to_payload(self) -> dict[str, Any]:
        return {
            "window_days": self.window_days,
            "measured_from": self.measured_from,
            "measured_to": self.measured_to,
            "days_measured": self.days_measured,
            "daily_events_low": self.daily_events_low,
            "daily_events_mid": self.daily_events_mid,
            "daily_events_high": self.daily_events_high,
            "daily_events_mean": self.daily_events_mean,
            "daily_rows_low": self.daily_rows_low,
            "daily_rows_mid": self.daily_rows_mid,
            "daily_rows_high": self.daily_rows_high,
            "daily_rows_mean": self.daily_rows_mean,
            "daily_bytes_mean": self.daily_bytes_mean,
            "bytes_per_row": self.bytes_per_row,
            "daily_bytes_low": self.daily_bytes_low,
            "daily_bytes_mid": self.daily_bytes_mid,
            "daily_bytes_high": self.daily_bytes_high,
            "one_year_bytes_low": self.one_year_bytes_low,
            "one_year_bytes_high": self.one_year_bytes_high,
            "five_year_bytes_low": self.five_year_bytes_low,
            "five_year_bytes_high": self.five_year_bytes_high,
            "source_rows": self.source_rows,
            "derived_rows": self.derived_rows,
            "derived_node_ratio": self.derived_node_ratio,
            "derived_ratio_first": self.derived_ratio_first,
            "derived_ratio_second": self.derived_ratio_second,
            "derived_ratio_growth": self.derived_ratio_growth,
            "derived_events_first": self.derived_events_first,
            "derived_events_second": self.derived_events_second,
            "derived_shape": self.derived_shape,
            "asset_bytes": self.asset_bytes,
            "audio_bytes": self.audio_bytes,
            "image_bytes": self.image_bytes,
            "saved_audio_minutes": self.saved_audio_minutes,
            "not_measured": dict(self.not_measured),
        }

def _local_days(first: str, last: str) -> list[str]:
    """The local day strings from first to last, both included."""

    try:
        start = date.fromisoformat(first)
        end = date.fromisoformat(last)
    except ValueError:
        return [last]
    if end < start:
        return [last]
    return [
        (start + timedelta(days=offset)).isoformat()
        for offset in range((end - start).days + 1)
    ]


class CapacityStore:
    """What the machine is storing, and how fast that grows (retention §4/§13).

    It MEASURES and it never deletes anything. The preview of what a
    retention policy would shed is computed by the same arithmetic the
    policy itself uses (``RetentionStore.plan``), so the preview cannot
    drift from the action that would follow it.
    """

    def __init__(
        self,
        engine: AsyncEngine,
        paths: AppPaths,
        *,
        clock: Clock | None = None,
    ) -> None:
        self._engine = engine
        self._paths = paths
        self._clock = clock or SystemClock()
        self._retention = RetentionStore(engine)

    async def storage_breakdown(self) -> StorageBreakdown:
        """The real bytes, by category (§4).

        The directories are walked, not estimated: a number that came from
        a table could disagree with the files that table is about.
        """

        db = self._paths.db_path
        free_bytes, disk_total = _free_space(self._paths.data)
        return StorageBreakdown(
            sqlite_bytes=_file_bytes(db),
            wal_bytes=_file_bytes(db.with_name(db.name + "-wal")),
            objects_bytes=_dir_bytes(self._paths.objects),
            resources_bytes=_dir_bytes(self._paths.resources),
            cache_bytes=_dir_bytes(self._paths.cache),
            logs_bytes=_dir_bytes(self._paths.logs),
            backups_bytes=_dir_bytes(self._paths.backups),
            staging_bytes=_dir_bytes(self._paths.staging),
            disk_free_bytes=free_bytes,
            disk_total_bytes=disk_total,
        )

    async def _logical_db_bytes(self) -> int:
        """The database's logical size in bytes (its pages), not the file's.

        The WAL is a log: it holds pages that have not been checkpointed yet
        and shrinks again at the next one. Folding it into "how much does one
        row cost" would make that number move with the checkpoint schedule
        instead of with the data.
        """

        async with self._engine.connect() as conn:
            pages = int((await conn.execute(text("PRAGMA page_count"))).scalar_one())
            page_size = int((await conn.execute(text("PRAGMA page_size"))).scalar_one())
        return pages * page_size

    async def _existing_tables(self) -> set[str]:
        """Which of the tables this build measures are actually there.

        A table can be retired by a later migration -- the observations
        table was retired in 0040 because nothing ever read it -- so the
        measurement asks the database what is there instead of assuming.
        """

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'table'")
                )
            ).all()
        return {str(r[0]) for r in rows}

    async def _daily_counts(self, table: str, column: str, start: str, end: str) -> dict[str, int]:
        """How many rows landed on each LOCAL day in the window.

        The day boundary is the local one (``date(..., 'localtime')``), the
        same boundary the rest of the app uses -- a rate per local day is
        the rate the person experiences.
        """

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        f"SELECT date({column}, 'localtime') AS day, COUNT(*) "
                        f"FROM {table} WHERE {column} >= :start AND {column} < :end "
                        "GROUP BY day"
                    ),
                    {"start": start, "end": end},
                )
            ).all()
        return {str(r[0]): int(r[1]) for r in rows if r[0] is not None}

    async def _table_counts(self, present: set[str]) -> dict[str, int]:
        """How many rows each growing table holds, in total."""

        counts: dict[str, int] = {}
        async with self._engine.connect() as conn:
            for table, _column in _GROWING_TABLES:
                if table not in present:
                    continue
                total = (
                    await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))
                ).scalar_one()
                counts[table] = int(total)
        return counts

    async def _asset_bytes(self) -> tuple[int, int, int]:
        """The assets' bytes: all of them, the audio, the images."""

        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT COALESCE(SUM(byte_size), 0), "
                        "COALESCE(SUM(CASE WHEN media_type LIKE 'audio/%' "
                        "THEN byte_size ELSE 0 END), 0), "
                        "COALESCE(SUM(CASE WHEN media_type LIKE 'image/%' "
                        "THEN byte_size ELSE 0 END), 0) "
                        "FROM assets"
                    )
                )
            ).first()
        if row is None:
            return (0, 0, 0)
        return (int(row[0]), int(row[1]), int(row[2]))

    async def _audio_minutes(self) -> tuple[float, int]:
        """How many minutes of saved audio there are, and how many were unreadable.

        The voice assets are WAV files and a WAV header carries its byte
        rate, so the duration is a measurement rather than an estimate. The
        objects a privacy vault encrypted cannot be read back: those are
        reported as unreadable instead of being counted as zero minutes.
        """

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT object_key, byte_size FROM assets "
                        "WHERE media_type LIKE 'audio/%'"
                    )
                )
            ).all()
        seconds = 0.0
        unreadable = 0
        for object_key, byte_size in rows:
            try:
                path = object_path_for(self._paths.objects, str(object_key))
                with path.open("rb") as handle:
                    header = handle.read(32)
            except (OSError, ObjectStoreError):
                unreadable += 1
                continue
            if len(header) < 32 or header[:4] != b"RIFF":
                unreadable += 1
                continue
            byte_rate = int.from_bytes(header[28:32], "little")
            if byte_rate <= 0:
                unreadable += 1
                continue
            seconds += int(byte_size) / byte_rate
        return (seconds / 60.0, unreadable)

    async def growth(self, *, window_days: int = 30) -> GrowthEstimate:
        """How fast the store grows, measured over a real window (§4).

        The span runs from the first day that has rows to today: the days
        BEFORE that are not zero-event days, they are days the app was not
        running yet, and counting them as zeros would understate the rate
        by a lot on a young install.
        """

        window = max(1, min(int(window_days), 365))
        end = self._clock.now()
        start = end - timedelta(days=window)
        start_iso = start.isoformat()
        end_iso = end.isoformat()

        present = await self._existing_tables()
        event_tables = {table for table, _column in _EVENT_TABLES}
        derived_tables = {table for table, _column in _DERIVED_TABLES}
        event_days: dict[str, int] = {}
        row_days: dict[str, int] = {}
        derived_days: dict[str, int] = {}
        for table, column in _GROWING_TABLES:
            if table not in present:
                continue
            counts = await self._daily_counts(table, column, start_iso, end_iso)
            is_event = table in event_tables
            is_derived = table in derived_tables
            for day, count in counts.items():
                row_days[day] = row_days.get(day, 0) + count
                if is_event:
                    event_days[day] = event_days.get(day, 0) + count
                if is_derived:
                    derived_days[day] = derived_days.get(day, 0) + count

        today = end.astimezone().date().isoformat()
        first = min([*row_days, today])
        days = _local_days(first, today)
        series_rows = [row_days.get(day, 0) for day in days]
        series_events = [event_days.get(day, 0) for day in days]

        # The SHAPE: the derived rows per event, first half against second
        # half (retention §15: the derived nodes must not grow FASTER than the
        # events). Measured over the window, not simulated over five years --
        # and the counts behind it are in the payload so a thin window cannot
        # pass as a verdict.
        half = len(days) // 2
        first_days, second_days = days[:half], days[half:]
        derived_first = sum(derived_days.get(day, 0) for day in first_days)
        derived_second = sum(derived_days.get(day, 0) for day in second_days)
        events_first = sum(event_days.get(day, 0) for day in first_days)
        events_second = sum(event_days.get(day, 0) for day in second_days)
        ratio_first = (derived_first / events_first) if events_first else None
        ratio_second = (derived_second / events_second) if events_second else None
        ratio_growth = (
            (ratio_second / ratio_first)
            if ratio_first and ratio_second is not None and ratio_first > 0
            else None
        )
        if ratio_first is None or ratio_second is None:
            shape = "unknown"
        elif ratio_second > ratio_first:
            shape = "rising"
        else:
            shape = "flat"

        totals = await self._table_counts(present)
        source_rows = sum(totals.get(table, 0) for table, _c in _EVENT_TABLES)
        derived_rows = sum(totals.get(table, 0) for table, _c in _DERIVED_TABLES)
        total_rows = sum(totals.values())

        # The LOGICAL size of the database, not the bytes on disk: the WAL is a
        # log that shrinks again at the next checkpoint, and folding it into
        # "how much does one row cost" makes the number swing with the
        # checkpoint schedule instead of with the data.
        db_bytes = await self._logical_db_bytes()
        bytes_per_row = (db_bytes / total_rows) if total_rows else 0.0

        # The band is percentiles of ONE quantity, so low <= mid <= high always
        # holds. The mean sits beside it: on a mostly quiet install the median
        # day is zero and the mean is the real rate.
        rows_low = _percentile(series_rows, 0.1)
        rows_mid = _percentile(series_rows, 0.5)
        rows_high = _percentile(series_rows, 0.9)
        events_low = _percentile(series_events, 0.1)
        events_mid = _percentile(series_events, 0.5)
        events_high = _percentile(series_events, 0.9)
        rows_mean = (sum(series_rows) / len(series_rows)) if series_rows else 0.0
        events_mean = (sum(series_events) / len(series_events)) if series_events else 0.0

        daily_bytes = {
            "low": int(rows_low * bytes_per_row),
            "mid": int(rows_mid * bytes_per_row),
            "high": int(rows_high * bytes_per_row),
            "mean": int(rows_mean * bytes_per_row),
        }
        asset_bytes, audio_bytes, image_bytes = await self._asset_bytes()
        audio_minutes, unreadable = await self._audio_minutes()

        not_measured: dict[str, str] = {
            "index_amplification": (
                "this SQLite build has no dbstat table, so the index pages "
                "cannot be told apart from the table pages"
            ),
        }
        if unreadable:
            not_measured["saved_audio_minutes"] = (
                f"{unreadable} audio object(s) could not be read back "
                "(encrypted or missing); their duration is not counted"
            )

        return GrowthEstimate(
            window_days=window,
            measured_from=days[0] if days else today,
            measured_to=today,
            days_measured=len(days),
            daily_events_low=events_low,
            daily_events_mid=events_mid,
            daily_events_high=events_high,
            daily_events_mean=events_mean,
            daily_rows_low=rows_low,
            daily_rows_mid=rows_mid,
            daily_rows_high=rows_high,
            daily_rows_mean=rows_mean,
            daily_bytes_mean=float(daily_bytes["mean"]),
            bytes_per_row=bytes_per_row,
            daily_bytes_low=daily_bytes["low"],
            daily_bytes_mid=daily_bytes["mid"],
            daily_bytes_high=daily_bytes["high"],
            one_year_bytes_low=daily_bytes["low"] * _YEAR_DAYS,
            one_year_bytes_high=daily_bytes["high"] * _YEAR_DAYS,
            five_year_bytes_low=daily_bytes["low"] * _FIVE_YEARS_DAYS,
            five_year_bytes_high=daily_bytes["high"] * _FIVE_YEARS_DAYS,
            source_rows=source_rows,
            derived_rows=derived_rows,
            derived_node_ratio=(derived_rows / source_rows) if source_rows else 0.0,
            derived_ratio_first=ratio_first,
            derived_ratio_second=ratio_second,
            derived_ratio_growth=ratio_growth,
            derived_events_first=events_first,
            derived_events_second=events_second,
            derived_shape=shape,
            asset_bytes=asset_bytes,
            audio_bytes=audio_bytes,
            image_bytes=image_bytes,
            saved_audio_minutes=audio_minutes,
            not_measured=not_measured,
        )

    async def retention_preview(self) -> list[dict[str, Any]]:
        """What each retention policy would shed -- counted, not performed.

        The same arithmetic the retention run uses (one helper), so this is
        the truth about what is about to happen rather than a second guess
        (retention §11: the user sees the impact first).

        A READ: it writes nothing. The default policies are written by the
        retention run at boot, and a capacity read that had to write first
        would fail on a database that is read-only -- which is exactly the
        situation where somebody wants to know how much space is left.
        """

        preview: list[dict[str, Any]] = []
        async with self._engine.connect() as conn:
            pols = (
                await conn.execute(
                    text(
                        "SELECT name, max_rows, keep_days, enabled "
                        "FROM retention_policies"
                    )
                )
            ).all()
            if not pols:
                # A fresh database: the policies the retention run would write
                # at boot. Reported, not written (this is a read).
                pols = [
                    (name, max_rows, keep_days, 1)
                    for name, max_rows, keep_days in self._retention.default_policies()
                ]
            for name, max_rows, keep_days, enabled in pols:
                if not int(enabled):
                    continue
                plan = await self._retention.plan(
                    conn, str(name), int(max_rows), int(keep_days)
                )
                if plan is None:
                    continue
                preview.append(
                    {
                        "policy": plan.name,
                        "table": plan.table,
                        "mode": plan.mode,
                        "total_rows": plan.total,
                        "max_rows": plan.max_rows,
                        "keep_days": plan.keep_days,
                        "would_remove": plan.would_remove,
                        "over_capacity": plan.overflow,
                        "aged_out": plan.aged,
                        "cutoff": plan.cutoff,
                    }
                )
        return preview

    async def retention_policies(self) -> list[dict[str, Any]]:
        """Every retention policy, what it says now, and what it would shed.

        The preview rides along with the settings: a person choosing a
        retention window should see the effect of that choice BEFORE choosing
        it (retention §11), not after.

        A READ, like the rest of this module: it writes nothing.
        """

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT name, max_rows, keep_days, enabled "
                        "FROM retention_policies ORDER BY name"
                    )
                )
            ).all()
        if not rows:
            rows = [
                (name, max_rows, keep_days, 1)
                for name, max_rows, keep_days in self._retention.default_policies()
            ]
        preview = {str(row["policy"]): row for row in await self.retention_preview()}
        policies: list[dict[str, Any]] = []
        for name, max_rows, keep_days, enabled in rows:
            plan = preview.get(str(name))
            policies.append(
                {
                    "policy": str(name),
                    "max_rows": int(max_rows),
                    "keep_days": int(keep_days),
                    "enabled": bool(int(enabled)),
                    "mode": (plan or {}).get("mode"),
                    "total_rows": (plan or {}).get("total_rows", 0),
                    "would_remove": (plan or {}).get("would_remove", 0),
                    "over_capacity": (plan or {}).get("over_capacity", 0),
                    "aged_out": (plan or {}).get("aged_out", 0),
                }
            )
        return policies

    async def set_retention_policy(
        self,
        name: str,
        *,
        keep_days: int | None = None,
        max_rows: int | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        """Change one retention policy (retention §10: the person sets them).

        The row it writes is the row the retention run reads, so the change is
        what the next run honours -- there is no second place where the
        answer could live.
        """

        stored = await self._retention.set_policy(
            name, max_rows=max_rows, keep_days=keep_days, enabled=enabled
        )
        if stored is None:
            raise ValueError(f"unknown retention policy: {name}")
        return stored

    async def table_rows(self, *, limit: int = 8) -> list[dict[str, Any]]:
        """Which tables hold the rows, biggest first.

        The row COUNT, not the bytes: this SQLite build has no dbstat, so the
        bytes per table cannot be measured (the index amplification is in
        `not_measured` for the same reason). The count is the honest proxy --
        and it is the one that points at the retention policies, which name
        tables too.
        """

        present = await self._existing_tables()
        counts = await self._table_counts(present)
        rows = [
            {"table": table, "rows": int(count)}
            for table, count in counts.items()
        ]
        rows.sort(key=lambda row: (-int(row["rows"]), str(row["table"])))
        return rows[: max(1, int(limit))]

    async def report(self, *, window_days: int = 30) -> dict[str, Any]:
        """Everything in one payload (the settings page reads this)."""

        breakdown = await self.storage_breakdown()
        growth = await self.growth(window_days=window_days)
        preview = await self.retention_preview()
        return {
            "storage": breakdown.to_payload(),
            "growth": growth.to_payload(),
            "table_rows": await self.table_rows(),
            "retention_preview": preview,
            "generated_at": self._clock.now().isoformat(),
        }
