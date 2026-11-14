# 引导探测不占事件循环（延后项 #4 的收口）。
#
# create_engine 的探测与决策全是同步阻塞调用：verify_page_key 对每个候选
# 做一次约 150ms 的 PBKDF2 页钥验证，header_is_plaintext_sqlite 读文件，
# stat 是同步系统调用。多密钥候选时串行数百毫秒——直接跑在事件循环里，
# 启动期的其它协程（IPC 握手、生命泵）全部停摆。
#
# 钉住的活性性质：页钥验证（人为放慢到 0.3s）在后台线程执行期间，事件
# 循环上的计时协程持续前进。若引导回到循环内同步执行，0.3s 里计数为 0
# （唯一的线程被占住）；off-loop 时 10ms 一次的 tick 至少走 10 步——
# 阈值落在两者之间，两个方向都有倍数级余量。

from __future__ import annotations

import asyncio
import pathlib

import pytest
import pytest_asyncio

from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.sqlcipher_driver import driver_available, verify_page_key

pytestmark = pytest.mark.skipif(
    not driver_available(), reason="sqlcipher3 driver not installed"
)

GOOD_KEY = "-".join(["bootstrap", "offloop", "good"])
PROBE_SECONDS = 0.3
TICK_SECONDS = 0.01
MIN_TICKS_DURING_PROBE = 10


@pytest_asyncio.fixture
async def encrypted_db(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> pathlib.Path:
    path = tmp_path / "state.db"
    monkeypatch.setenv("SORA_DB_KEY", GOOD_KEY)
    engine = await create_engine(path)
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)
    return path


async def test_slow_page_key_verification_does_not_block_the_loop(
    encrypted_db: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_verify = verify_page_key

    async def slow_verify_runs_in_thread() -> int:
        ticks = 0

        async def ticker() -> None:
            nonlocal ticks
            while True:
                await asyncio.sleep(TICK_SECONDS)
                ticks += 1

        def slow_verify(path: pathlib.Path, key: str) -> bool:
            # 阻塞当前线程 0.3s：off-loop 时这是执行器线程，循环照常转。
            import time

            time.sleep(PROBE_SECONDS)
            return real_verify(path, key)

        monkeypatch.setattr(
            "sora.store.sqlcipher_driver.verify_page_key", slow_verify
        )
        ticker_task = asyncio.create_task(ticker())
        try:
            engine = await create_engine(encrypted_db)
        finally:
            ticker_task.cancel()
        await dispose_engine(engine)
        return ticks

    ticks = await slow_verify_runs_in_thread()
    assert ticks >= MIN_TICKS_DURING_PROBE, (
        f"页钥验证期间事件循环只走了 {ticks} 步——引导回到了循环内同步执行"
    )


async def test_the_liveness_assertion_can_detect_blocking() -> None:
    """负对照：同样的计数器在循环内同步 sleep 时必然为 0。

    协作式调度下，协程里的同步 sleep 不可被抢占——计时任务一次都跑不到。
    这证明上面的阈值确实能区分两种执行位置，门不是恒绿。
    """
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(TICK_SECONDS)
            ticks += 1

    async def blocks_the_loop() -> None:
        import time

        time.sleep(PROBE_SECONDS)

    ticker_task = asyncio.create_task(ticker())
    try:
        await blocks_the_loop()
    finally:
        ticker_task.cancel()
    assert ticks == 0, "同步 sleep 期间循环仍在走——负对照失去意义"
