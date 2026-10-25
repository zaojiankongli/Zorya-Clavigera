"""她有没有在动，面板要说实话（P-207）。

P-206 把 sweep 接到心跳，但**没有任何界面能分辨两种空**：

- 「她没什么要问」（sweep 跑过，没东西可加）；
- 「她从来没看过」（自主性关着，sweep 一次没跑）。

两种空长得一模一样，而第二种会被读成第一种——**把闲置当成默契**。这一片让读面带上「最近一次整理」。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sora.ipc.handlers.life import curiosity_list
from sora.presence.curiosity import CuriosityStore
from sora.presence.curiosity_sweep import CuriositySweepRunner
from sora.protocol.messages import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


class _Producer:
    def __init__(self, rows: int = 0) -> None:
        self._rows = rows

    async def sweep(self):
        return [{"id": str(index)} for index in range(self._rows)]


async def _store(tmp_path):
    engine = await create_engine(tmp_path / "curiosity.db")
    await apply_migrations(engine)
    store = CuriosityStore(engine)
    await store.ensure_schema()
    return store, engine


async def test_never_swept_reads_as_never(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    runner = CuriositySweepRunner(_Producer())

    class _Ctx:
        curiosity = store
        curiosity_sweep = runner

    reply = await curiosity_list(_Ctx(), Envelope(type="curiosity.list", payload={}))
    assert reply.payload["sweep"] == {"at": None, "added": 0}, (
        "a surface must be able to say she never looked, not just that the list is empty"
    )
    await dispose_engine(engine)


async def test_a_sweep_is_reported_with_its_count(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    runner = CuriositySweepRunner(_Producer(rows=2))
    await runner.maybe_sweep(datetime(2026, 10, 26, 9, 0, tzinfo=UTC))

    class _Ctx:
        curiosity = store
        curiosity_sweep = runner

    reply = await curiosity_list(_Ctx(), Envelope(type="curiosity.list", payload={}))
    sweep = reply.payload["sweep"]
    assert sweep["added"] == 2
    assert sweep["at"] is not None and sweep["at"].startswith("2026-10-26T09:00")
    await dispose_engine(engine)


def test_the_panel_says_which_empty_it_is() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    panel = (root / "shell" / "src" / "components" / "SettingsPanel.vue").read_text(
        encoding="utf-8"
    )
    assert 'data-testid="curiosity-sweep"' in panel
    assert 'data-testid="curiosity-never"' in panel
    assert "自主性关着的时候" in panel, (
        "the never-ran line must name the likely reason instead of shrugging"
    )