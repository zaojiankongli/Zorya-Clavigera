"""广播对每个订阅者单独成对：一个窗口断了不能让别的窗口收不到，也不能没有痕迹。"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from sora.ipc import CoreContext
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest.fixture
async def context(tmp_path: Path):
    engine = await create_engine(tmp_path / "emit-isolation.db")
    await apply_migrations(engine)
    ctx = CoreContext(
        token="emit-token", data_dir=str(tmp_path), health_fn=lambda: {"status": "ok"}
    )
    yield ctx
    await dispose_engine(engine)


async def test_one_failing_window_does_not_stop_the_others(context, caplog) -> None:
    seen: list[tuple[str, int, int]] = []

    async def broken(type_: str, payload: dict, seq: int) -> None:
        raise RuntimeError("socket gone")

    async def healthy(type_: str, payload: dict, seq: int) -> None:
        seen.append((type_, int(payload["n"]), seq))

    context.add_emitter(broken)
    context.add_emitter(healthy)
    with caplog.at_level(logging.WARNING):
        await context.emit("probe.event", {"n": 1})
        await context.emit("probe.event", {"n": 2})

    assert seen == [("probe.event", 1, 1), ("probe.event", 2, 2)]
    assert caplog.text.count("broadcast emitter failed") == 2, "断掉的窗口没有留下痕迹"


async def test_the_seq_advances_even_with_no_window(context) -> None:
    """序号数的是这个进程广播了什么，不是谁在听。"""

    before = context.event_seq
    await context.emit("probe.event", {})
    assert context.event_seq == before + 1
