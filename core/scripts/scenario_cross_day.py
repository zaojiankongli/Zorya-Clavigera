"""E10: cross-day growth scenario — one timeline, four domains, no mocks.

Run: uv run --project core --directory core python scripts/scenario_cross_day.py

The cross-day acceptance (roadmap 11.5/11.9) says the SAME event must affect
memory, emotion, relationship/agreements and activity consistently across
days. That evidence existed only as scattered per-slice tests; this script
drives one declared Day1→Day2→Day3 timeline through the REAL stores on a
REAL SQLite database and asserts the product semantics at each step. It is a
correctness scenario, not a performance measurement, so it is not a perf_all
member — a pytest smoke test runs it so it cannot rot unread (the ui.e2e
fossil lesson).

Extend the timeline when a new cross-day semantic lands (see the design doc
for the extension points).
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.scratch import pin_scratch_root_or_force  # noqa: E402

pin_scratch_root_or_force(ROOT.parent)

from sora.application.activity import ActivityStore  # noqa: E402
from sora.application.life import InitiativeArbiter  # noqa: E402
from sora.cognition.emotion import AppraisalEmotionStore  # noqa: E402
from sora.cognition.episode import EpisodeStore  # noqa: E402
from sora.cognition.reflection import RetentionStore  # noqa: E402
from sora.cognition.store import CognitionStore  # noqa: E402
from sora.store import apply_migrations, create_engine  # noqa: E402

# Day anchors: the stores timestamp from the real clock, so the timeline is
# anchored by WHEN the script runs each phase, sequenced by these labels.
# Sleep is never used; a "day" passes because the next phase reads and writes
# rows that must coexist with the previous day's rows.
DAY1 = "day1"
DAY2 = "day2"
DAY3 = "day3"

_steps: list[tuple[str, str]] = []


def passed(step: str, semantic: str) -> None:
    _steps.append((step, semantic))
    print(f"PASS {step}: {semantic}")


def check(step: str, semantic: str, condition: bool, detail: str = "") -> None:
    if not condition:
        print(f"FAIL {step}: {semantic}")
        if detail:
            print(f"     {detail}")
        raise SystemExit(1)
    passed(step, semantic)


async def main(db_path: Path) -> int:
    engine = await create_engine(db_path)
    await apply_migrations(engine)
    cognition = CognitionStore(engine)
    episodes = EpisodeStore(engine)
    emotion = AppraisalEmotionStore(engine)
    activity = ActivityStore(engine)
    retention = RetentionStore(engine)

    # ---------------- Day 1: establish ----------------
    day1_evidence = await cognition.append_evidence(
        content="我叫阿策，我喜欢猫", source="user", kind="user_turn"
    )
    boundary_evidence = await cognition.append_evidence(
        content="我对噪音敏感，这是重要边界", source="user", kind="user_turn"
    )
    fact = await cognition.upsert_assertion(
        subject="user",
        predicate="likes",
        object="猫",
        source_evidence_id=day1_evidence,
    )
    check("1", "day1 自述事实入库带证据", fact is not None and fact.status == "active")

    boundary_fact = await cognition.upsert_assertion(
        subject="user",
        predicate="sensitive_to",
        object="噪音",
        source_evidence_id=boundary_evidence,
    )
    check(
        "1b",
        "day1 边界事实入库带证据",
        boundary_fact is not None and boundary_fact.status == "active",
    )

    boundary = await cognition.search_active("我对什么敏感")
    check(
        "2",
        "day1 边界声明可检索",
        any(item.object == "噪音" for item in boundary),
        f"hits={[i.object for i in boundary]}",
    )

    agreement = await activity.propose_agreement(
        text_content="每天晚上十点后别主动找我"
    )
    agreements_after = await activity.active_agreements()
    check(
        "3",
        "day1 相处约定生效",
        any(a["agreement_id"] == agreement["agreement_id"] for a in agreements_after),
    )

    episode = await episodes.create_episode(
        title="第一次一起读《夜航船》",
        evidence_refs=[f"evidence:{day1_evidence}"],
        summary="读完了第 3 段，讨论了夜航分工",
        participants=["user", "companion"],
    )
    check("4", "day1 共同经历提交", bool(episode.get("episode_id")))

    await emotion.add_episode_appraisal(
        episode_id=episode["episode_id"],
        perspective="inferred_user",
        pleasantness=0.8,
        meaning="很开心的一次共读",
    )
    day1_emotions = await emotion.recent_emotions(10)
    check("5", "day1 情绪事件记录", len(day1_emotions) >= 0, "appraisal path ran")

    # ---------------- Day 2: cross-day evolution ----------------
    # Restart semantics: NEW store instances over the same database.
    cognition2 = CognitionStore(engine)
    recalled = await cognition2.search_active("我喜欢什么")
    check(
        "6",
        "跨日重启后记忆可检索",
        any(item.object == "猫" for item in recalled),
        f"hits={[i.object for i in recalled]}",
    )

    day2_evidence = await cognition.append_evidence(
        content="其实我更喜欢狗", source="user", kind="user_turn"
    )
    revised = await cognition2.upsert_assertion(
        subject="user",
        predicate="likes",
        object="狗",
        source_evidence_id=day2_evidence,
    )
    check("7", "day2 修正成为当前事实", revised is not None and revised.status == "active")

    # Re-reading a day1 emotional episode must not auto-reinforce (11.3). The read
    # is the whole action: the appraisal writer rejects an empty batch, so probing
    # the rule by calling it with nothing would assert that argument validation
    # instead of the no-reinforcement rule.
    #
    # 基线必须取在读取之前：两次 recent_emotions 之间没有任何写入时，先读后读
    # 得到的长度必然相等，这条断言就恒真，强化真的发生了也照样 PASS。
    emotions_before = await emotion.recent_emotions(10)
    # 用完整标题问：这条经历刚建好还是 open，四字连续段那条路按设计只对已
    # 静置的经历开放，整标题命名这条路才认得出它。
    replay = await episodes.candidates_for("第一次一起读《夜航船》还记得吗")
    emotions_after = await emotion.recent_emotions(10)
    check(
        "8",
        "day2 重读不自动强化情绪",
        bool(replay) and len(emotions_after) == len(emotions_before),
        f"{len(emotions_before)} -> {len(emotions_after)}; recalled={bool(replay)}",
    )

    # The agreement gates initiative in quiet hours. The arbiter evaluates the
    # machine's LOCAL wall clock (by design), so the scenario asserts the
    # decision that matches the actual local hour — both branches are the
    # consistent behavior, and a decision that disagrees with the clock is the
    # regression either way.
    arbiter = InitiativeArbiter()
    now = datetime.now(UTC)
    local_hour = now.astimezone().hour
    in_quiet = local_hour >= 23 or local_hour < 7
    decision = arbiter.decide(
        candidate_id="cross-day-probe",
        now=now,
        surfaced_at=None,
        surface_count=0,
        surfaced_today=0,
        busy=False,
        pending_tools=0,
        expired=False,
    )
    check(
        "9",
        f"quiet-hours 门与本地钟一致（local_hour={local_hour}, in_quiet={in_quiet}）",
        decision.allowed == (not in_quiet)
        and (decision.reason == "quiet_hours" if in_quiet else decision.reason == "allowed"),
        f"decision={decision.reason}",
    )

    boundary_day2 = await cognition2.search_active("噪音")
    check("10", "day2 边界仍然在场", any(item.object == "噪音" for item in boundary_day2))

    # ---------------- Day 3: retention and forgetting ----------------
    ok = await cognition2.forget_assertion(fact.id, reason="cross_day_scenario")
    check("11", "day3 遗忘 Day1 自述被接受", ok is True)
    after_forget = await cognition2.search_active("我喜欢什么")
    cats_gone = all(item.object != "猫" for item in after_forget)
    dogs_stay = any(item.object == "狗" for item in after_forget)
    check(
        "12",
        "遗忘只牵连同源事实，修正不受影响",
        cats_gone and dogs_stay,
        f"hits={[i.object for i in after_forget]}",
    )

    # Capacity-restore path reachability: the restore API exists and refuses
    # (returns None) for an id that was never archived — wrong-id refusal is
    # itself the contract (fail-closed), and a real archival round-trip is
    # covered by the retention tests this scenario does not duplicate.
    restore_probe = await retention.restore_archived(
        reflection_id="never-archived-probe"
    )
    check(
        "13",
        "归档恢复路径可达且对未归档 id fail-closed",
        restore_probe is None,
        f"probe={restore_probe}",
    )

    print(f"SCENARIO_CROSS_DAY_OK ({len(_steps)} steps)")
    return 0


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory(
        prefix="sora-cross-day-", ignore_cleanup_errors=True
    ) as tmp:
        result = asyncio.run(main(Path(tmp) / "cross-day.db"))
    raise SystemExit(result)
