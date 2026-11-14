# R4 的门禁：观众消息池的边界。
#
# 三件事必须成立：噪声进不来、刷屏占不满窗口、观众的话永远不落在数据库里。

from __future__ import annotations

from pathlib import Path

import pytest

from sora.gateway.audience import (
    MAX_CHARS,
    PER_SENDER_MAX,
    AudiencePool,
)

SOURCE = (
    Path(__file__).resolve().parent.parent
    / "core"
    / "src"
    / "sora"
    / "gateway"
    / "audience.py"
)


def _pool(**kwargs) -> AudiencePool:
    kwargs.setdefault("clock", lambda: 1000.0)
    return AudiencePool(**kwargs)


def _say(pool: AudiencePool, text: str, *, sender: str = "u1", now: float = 1000.0) -> str:
    return pool.ingest(platform="onebot", room="r1", sender=sender, text=text, now=now)


def test_a_normal_question_is_kept_and_found() -> None:
    pool = _pool()
    assert _say(pool, "你今天心情怎么样？") == "accepted"
    candidate = pool.candidate(now=1000.0)
    assert candidate is not None
    assert candidate.text == "你今天心情怎么样？"
    assert candidate.reason == "audience.question"


def test_noise_never_enters_the_pool() -> None:
    pool = _pool()
    assert _say(pool, "1") == "too_short"
    assert _say(pool, "啊" * (MAX_CHARS + 1)) == "too_long"
    assert _say(pool, "😀😀😀") == "unreadable"
    assert _say(pool, "看这个 https://example.com") == "link"
    # 裸域名与微信号是同一类噪声，而且是最常见的两种：只测 http:// 会漏掉
    # 正则里某一条分支写坏的情况（R4 的 OCR 就这样抓出过一次）。
    assert _say(pool, "去 www.example.com 看看") == "link"
    assert _say(pool, "加个 vx 聊") == "link"
    assert pool.stats(now=1000.0)["held"] == 0


def test_the_same_sender_cannot_repeat_the_same_line() -> None:
    pool = _pool()
    assert _say(pool, "在吗") == "accepted"
    assert _say(pool, "在吗") == "duplicate"
    assert pool.stats(now=1000.0)["held"] == 1


def test_one_sender_cannot_flood_the_window() -> None:
    pool = _pool()
    for index in range(PER_SENDER_MAX):
        assert _say(pool, f"第{index}个问题是什么") == "accepted"
    assert _say(pool, "还有一个问题是什么") == "sender_flood"
    # 换一个人仍然能进来
    assert _say(pool, "我也想问问为什么", sender="u2") == "accepted"


def test_the_pool_is_bounded_and_says_so() -> None:
    pool = _pool(size=3)
    for index in range(4):
        _say(pool, f"第{index}个问题是什么", sender=f"u{index}")
    assert pool.stats(now=1000.0)["held"] == 3
    assert pool.counters["evicted"] == 1


def test_statements_do_not_become_candidates() -> None:
    pool = _pool()
    _say(pool, "今天有点冷")
    assert pool.candidate(now=1000.0) is None


def test_the_newest_question_wins() -> None:
    pool = _pool()
    _say(pool, "第一个问题是什么", now=1000.0)
    _say(pool, "第二个问题是什么", sender="u2", now=1010.0)
    candidate = pool.candidate(now=1010.0)
    assert candidate is not None
    assert candidate.text == "第二个问题是什么"


def test_old_messages_leave_the_window() -> None:
    pool = _pool(window_s=30.0)
    _say(pool, "很久以前的问题", now=1000.0)
    assert pool.candidate(now=1060.0) is None
    assert pool.stats(now=1060.0)["recent"] == 0
    # 但还在环里：窗口是候选范围，容量才是内存上限。
    assert pool.stats(now=1060.0)["held"] == 1


def test_a_candidate_is_consumed_once() -> None:
    pool = _pool()
    _say(pool, "同一个问题是什么？")
    candidate = pool.candidate(now=1000.0)
    assert candidate is not None
    assert pool.consume(candidate) is True
    assert pool.candidate(now=1000.0) is None
    # 同一个候选不能被取走两次：第二次必须报告「没这条」。
    assert pool.consume(candidate) is False


def test_limits_must_be_positive() -> None:
    with pytest.raises(ValueError):
        AudiencePool(size=0)
    with pytest.raises(ValueError):
        AudiencePool(window_s=0)
    with pytest.raises(ValueError):
        AudiencePool(per_sender_max=0)


# --- 结构化事件分层 ---


def test_an_event_is_accepted_even_when_short() -> None:
    """订阅提醒的正文可能很短，平台已经确认过它是真事。"""

    pool = AudiencePool(clock=lambda: 0.0)
    verdict = pool.ingest(
        platform="twitch",
        room="sora",
        sender="alice",
        text="订阅了",
        event="subscription",
        now=0.0,
    )
    assert verdict == "accepted"
    assert pool.recent(now=0.0)[0].event == "subscription"


def test_an_undeclared_event_name_is_refused() -> None:
    pool = AudiencePool(clock=lambda: 0.0)
    verdict = pool.ingest(
        platform="twitch", room="sora", sender="a", text="x", event="boost", now=0.0
    )
    assert verdict == "unknown_event"
    assert pool.recent(now=0.0) == []


def test_an_event_outranks_a_question() -> None:
    pool = AudiencePool(clock=lambda: 0.0)
    pool.ingest(
        platform="twitch", room="sora", sender="asker", text="这个游戏怎么玩？", now=0.0
    )
    pool.ingest(
        platform="twitch", room="sora", sender="fan", text="订阅了", event="subscription", now=1.0
    )
    candidate = pool.candidate(now=2.0)
    assert candidate is not None
    assert candidate.reason == "audience.event.subscription"
    assert candidate.sender == "fan"
    # 事件的基准分高于任何弹幕候选（弹幕上限是 1.0）。
    assert candidate.score > 1.0


def test_among_events_the_newest_wins() -> None:
    pool = AudiencePool(clock=lambda: 0.0)
    pool.ingest(
        platform="twitch", room="s", sender="a", text="订阅了", event="subscription", now=0.0
    )
    pool.ingest(
        platform="twitch", room="s", sender="b", text="发起了 raid", event="raid", now=5.0
    )
    candidate = pool.candidate(now=6.0)
    assert candidate is not None
    assert candidate.reason == "audience.event.raid"


def test_stats_report_the_event_layers() -> None:
    pool = AudiencePool(clock=lambda: 0.0)
    pool.ingest(
        platform="twitch", room="s", sender="a", text="订阅了", event="subscription", now=0.0
    )
    pool.ingest(
        platform="twitch", room="s", sender="b", text="发起了 raid", event="raid", now=1.0
    )
    stats = pool.stats(now=2.0)
    assert stats["events"] == {"subscription": 1, "raid": 1}


def test_the_pool_never_reaches_a_database() -> None:
    """观众的话不是用户的事实：这个模块不许出现任何持久化入口。"""

    source = SOURCE.read_text(encoding="utf-8")
    for forbidden in ("sqlite", "create_engine", "sqlalchemy", "insert_evidence", "assertion"):
        assert forbidden not in source.lower(), (
            f"{forbidden} in the audience pool: audience messages must never become "
            "a fact about the person at the keyboard"
        )
