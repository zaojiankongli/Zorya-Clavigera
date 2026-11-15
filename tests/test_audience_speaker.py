# R4b 的门禁：观众问题变成一次真正的回答。
#
# 四条不变量：回合在跑不答；两条之间要隔开；当天有上限；答完不重复答同一条。

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from sora.application.audience_speaker import (
    AudienceReplyPolicy,
    AudienceSpeaker,
    audience_policy_from_env,
)
from sora.gateway.audience import AudiencePool


class FakeClock:
    def __init__(self) -> None:
        self.now_value = datetime(2026, 11, 12, 20, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self.now_value

    def advance(self, seconds: float) -> None:
        self.now_value = self.now_value + timedelta(seconds=seconds)


class FakeRuns:
    def __init__(self) -> None:
        self.busy = False

    def has_active_run(self) -> bool:
        return self.busy


def _pool(clock: FakeClock) -> AudiencePool:
    return AudiencePool(clock=lambda: clock.now().timestamp())


def _ask(pool: AudiencePool, clock: FakeClock, text: str = "你叫什么名字？") -> None:
    assert (
        pool.ingest(
            platform="onebot",
            room="r1",
            sender="viewer",
            text=text,
            now=clock.now().timestamp(),
        )
        == "accepted"
    )


def _speaker(pool, runs, clock, answer, **policy_kwargs) -> AudienceSpeaker:
    policy = AudienceReplyPolicy(**policy_kwargs) if policy_kwargs else AudienceReplyPolicy()
    return AudienceSpeaker(pool=pool, answer=answer, runs=runs, policy=policy, clock=clock)


def test_a_speaker_cannot_be_built_without_declaring_a_policy() -> None:
    """构造一个 speaker 就是一次「开始回答观众」的声明，没有默认值可依赖。"""

    with pytest.raises(TypeError):
        AudienceSpeaker(pool=AudiencePool(), answer=lambda c: None, runs=FakeRuns())  # type: ignore[call-arg]


@pytest.mark.asyncio
async def test_a_question_becomes_an_answer_and_leaves_the_pool() -> None:
    clock = FakeClock()
    pool = _pool(clock)
    runs = FakeRuns()
    asked: list[str] = []

    async def answer(candidate) -> bool:
        asked.append(candidate.text)
        return True

    speaker = _speaker(pool, runs, clock, answer)
    _ask(pool, clock)
    assert await speaker.tick_once() == "answered"
    assert asked == ["你叫什么名字？"]
    assert pool.stats(now=clock.now().timestamp())["held"] == 0
    assert speaker.counters["answered"] == 1


@pytest.mark.asyncio
async def test_a_failed_answer_leaves_the_question_for_the_next_tick() -> None:
    clock = FakeClock()
    pool = _pool(clock)
    runs = FakeRuns()
    calls: list[int] = []

    async def answer(candidate) -> bool:
        calls.append(1)
        return False

    speaker = _speaker(pool, runs, clock, answer)
    _ask(pool, clock)
    assert await speaker.tick_once() == "failed"
    assert pool.stats(now=clock.now().timestamp())["held"] == 1
    assert speaker.counters["failed"] == 1
    assert calls == [1]


@pytest.mark.asyncio
async def test_a_turn_in_flight_holds_everything() -> None:
    clock = FakeClock()
    pool = _pool(clock)
    runs = FakeRuns()
    runs.busy = True

    async def answer(candidate) -> bool:  # pragma: no cover - must not run
        raise AssertionError("no answer while a turn is in flight")

    speaker = _speaker(pool, runs, clock, answer)
    _ask(pool, clock)
    assert await speaker.tick_once() == "run_in_flight"
    assert pool.stats(now=clock.now().timestamp())["held"] == 1


@pytest.mark.asyncio
async def test_two_answers_are_separated_by_the_gap() -> None:
    clock = FakeClock()
    pool = _pool(clock)
    runs = FakeRuns()

    async def answer(candidate) -> bool:
        return True

    speaker = _speaker(pool, runs, clock, answer, min_gap_s=20.0)
    _ask(pool, clock, "第一个问题？")
    assert await speaker.tick_once() == "answered"
    _ask(pool, clock, "第二个问题？")
    assert await speaker.tick_once() == "too_soon"
    clock.advance(21.0)
    _ask(pool, clock, "第三个问题？")
    assert await speaker.tick_once() == "answered"


@pytest.mark.asyncio
async def test_the_day_has_a_cap() -> None:
    clock = FakeClock()
    pool = _pool(clock)
    runs = FakeRuns()

    async def answer(candidate) -> bool:
        return True

    speaker = _speaker(pool, runs, clock, answer, min_gap_s=0.0, daily_cap=2)
    for index in range(2):
        _ask(pool, clock, f"第{index}个问题？")
        assert await speaker.tick_once() == "answered"
    _ask(pool, clock, "第三个问题？")
    assert await speaker.tick_once() == "daily_cap"
    assert pool.stats(now=clock.now().timestamp())["held"] == 1


@pytest.mark.asyncio
async def test_a_broken_question_is_given_up_after_three_tries() -> None:
    clock = FakeClock()
    pool = _pool(clock)
    runs = FakeRuns()
    attempts: list[int] = []

    async def answer(candidate) -> bool:
        attempts.append(1)
        return False

    speaker = _speaker(pool, runs, clock, answer, min_gap_s=0.0)
    _ask(pool, clock, "永远答不出来的问题？")
    for _ in range(3):
        assert await speaker.tick_once() == "failed"
    assert len(attempts) == 3
    assert speaker.counters["given_up"] == 1
    assert pool.stats(now=clock.now().timestamp())["held"] == 0
    assert await speaker.tick_once() == "no_question"


@pytest.mark.asyncio
async def test_two_concurrent_ticks_answer_only_once() -> None:
    clock = FakeClock()
    pool = _pool(clock)
    runs = FakeRuns()
    gate = asyncio.Event()
    answered: list[str] = []

    async def answer(candidate) -> bool:
        answered.append(candidate.text)
        await gate.wait()
        return True

    speaker = _speaker(pool, runs, clock, answer, min_gap_s=0.0)
    _ask(pool, clock, "并发下的问题？")
    first = asyncio.create_task(speaker.tick_once())
    await asyncio.sleep(0)
    second = asyncio.create_task(speaker.tick_once())
    await asyncio.sleep(0.05)
    gate.set()
    results = await asyncio.gather(first, second)
    assert sorted(results) == ["answered", "no_question"]
    assert answered == ["并发下的问题？"]


@pytest.mark.asyncio
async def test_nothing_to_answer_is_not_an_error() -> None:
    clock = FakeClock()
    pool = _pool(clock)
    runs = FakeRuns()

    async def answer(candidate) -> bool:  # pragma: no cover - must not run
        raise AssertionError("there was no question")

    speaker = _speaker(pool, runs, clock, answer)
    assert await speaker.tick_once() == "no_question"
    assert speaker.counters["no_question"] == 1


def test_the_switch_is_off_until_it_says_answer() -> None:
    assert audience_policy_from_env({}) is None
    assert audience_policy_from_env({"SORA_AUDIENCE": ""}) is None
    for raw in ("on", "1", "true", "stage"):
        assert audience_policy_from_env({"SORA_AUDIENCE": raw}) is None
    assert audience_policy_from_env({"SORA_AUDIENCE": "answer"}) is not None
    assert audience_policy_from_env({"SORA_AUDIENCE": " ANSWER "}) is not None


@pytest.mark.parametrize(
    "kwargs",
    [{"poll_interval_s": 0}, {"min_gap_s": -1}, {"daily_cap": 0}],
)
def test_impossible_limits_are_refused(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        AudienceReplyPolicy(**kwargs)

@pytest.mark.asyncio
async def test_an_answer_that_raises_counts_as_a_failure_and_is_given_up() -> None:
    """答一次崩了与答不出来同样处理：不折算的话它会按轮询节奏一直重来，计数还看不出来。"""

    clock = FakeClock()
    pool = _pool(clock)
    runs = FakeRuns()

    async def answer(candidate) -> bool:
        raise RuntimeError("model down")

    speaker = _speaker(pool, runs, clock, answer)
    _ask(pool, clock)
    assert await speaker.tick_once() == "failed"
    assert speaker.counters["failed"] == 1
    assert pool.stats(now=clock.now().timestamp())["held"] == 1

    await speaker.tick_once()
    assert await speaker.tick_once() == "failed"
    assert pool.stats(now=clock.now().timestamp())["held"] == 0
    assert speaker.counters["given_up"] == 1
