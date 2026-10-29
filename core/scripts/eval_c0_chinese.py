"""C0 Chinese evaluation CLI. Usage: uv run python scripts/eval_c0_chinese.py"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path

from sora.application.activity import ActivityStore
from sora.application.conversation import ConversationStore
from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.store import CognitionStore, extract_user_assertions
from sora.cognition.world import Metacognition
from sora.ports.model import OfflineModel
from sora.runtime.runs import RunController
from sora.scratch import pin_scratch_root_or_force
from sora.store import apply_migrations, create_engine, dispose_engine


async def run_all() -> int:
    """Own the scratch directory, so a run cannot leave one behind.

    `pin_scratch_root()` moves the root out of the worktree only when a base
    outside it accepts file creation, and an ad-hoc shell-launched child may have
    no such base (measured 2026-10-18: every candidate answered PermissionError
    from a plain `uv run python`). When the pin gives up, `mkdtemp` falls back to
    os.curdir and the `sora-c0-eval-*` directory lands in `core/` -- which is the
    litter that showed up in this worktree for many rounds, attributed to "another
    agent's eval run" because nothing here said otherwise.

    The try/finally covers the exception path too, and `dispose_engine` moved in
    here for the same reason it did in `loop_lag.py` (round 43): leaving it inside
    the body meant an early abort skipped it and the engine kept the file handle.
    """
    pin_scratch_root_or_force()
    tmp = Path(tempfile.mkdtemp(prefix="sora-c0-eval-"))
    engine = None
    try:
        engine = await create_engine(tmp / "state.db")
        return await _run_all(engine, tmp)
    finally:
        if engine is not None:
            await dispose_engine(engine)
        shutil.rmtree(tmp, ignore_errors=True)


async def _run_all(engine, tmp: Path) -> int:  # type: ignore[no-untyped-def]
    await apply_migrations(engine)
    cog = CognitionStore(engine)
    results: list[tuple[str, bool, str]] = []

    # CN-01
    ev = await cog.append_evidence(content="我叫阿策", source="eval")
    await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=ev
    )
    hits = await cog.search_active("阿策")
    results.append(("CN-01 召回称呼", any(h.object == "阿策" for h in hits), ""))

    # CN-02
    items = extract_user_assertions("别叫我阿策，叫我小策")
    for i in items:
        await cog.upsert_assertion(
            subject=i["subject"],
            predicate=i["predicate"],
            object=i["object"],
            source_evidence_id=ev,
        )
    active = [a for a in await cog.list_active_assertions() if a.predicate == "name"]
    ok = [a.object for a in active] == ["小策"]
    results.append(("CN-02 改写称呼", ok, str([a.object for a in active])))

    # CN-03
    ev2 = await cog.append_evidence(content="我喜欢猫", source="eval")
    a_cat = await cog.upsert_assertion(
        subject="user", predicate="likes", object="猫", source_evidence_id=ev2
    )
    await cog.forget_assertion(a_cat.id)
    hits_cat = await cog.search_active("猫")
    late = await cog.upsert_assertion(
        subject="user", predicate="likes", object="猫", source_evidence_id=ev2
    )
    ok = all(h.object != "猫" for h in hits_cat) and late is None
    results.append(("CN-03 删除与墓碑", ok, ""))

    # CN-04
    meta = Metacognition(engine)
    res = await meta.assess(query="你喜欢什么颜色", hit_count=0)
    results.append(
        ("CN-04 无证据 abstain", res["decided_action"] == "abstain", res["decided_action"])
    )

    # CN-05
    inv = extract_user_assertions("你喜欢狗吗")
    hits_dog = await cog.search_active("狗")
    ok = inv == [] and all(h.object != "狗" for h in hits_dog)
    results.append(("CN-05 不编造喜欢狗", ok, ""))

    # CN-06 — after supersede, active name is 小策; FTS must still work without vectors
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    hits_novec = await cog.search_active("小策")
    results.append(("CN-06 FTS 无向量", any(h.object == "小策" for h in hits_novec), ""))

    # CN-07
    store = ConversationStore(engine)

    async def emit(t: str, p: dict) -> None:
        pass

    runs = RunController(store, OfflineModel(), emit=emit, cognition=cog)
    s1 = await runs.send(conversation_id=None, text="我住在上海")
    if s1["run_id"] in runs._active:
        await runs._active[s1["run_id"]].task
    await asyncio.sleep(0.05)
    active_sh = await cog.list_active_assertions()
    s2 = await runs.send(conversation_id=None, text="你还记得什么")
    if s2["run_id"] in runs._active:
        await runs._active[s2["run_id"]].task
    hits_sh = await cog.search_active("上海")
    ok = (
        s1["conversation_id"] != s2["conversation_id"]
        and any(a.predicate == "lives_in" for a in active_sh)
        and any(h.predicate == "lives_in" for h in hits_sh)
    )
    results.append(("CN-07 跨会话检索", ok, ""))

    # CN-08
    act = ActivityStore(engine)
    runs2 = RunController(store, OfflineModel(), emit=emit, cognition=cog, activity=act)
    s3 = await runs2.send(conversation_id=None, text="我们一起写个故事吧")
    if s3["run_id"] in runs2._active:
        await runs2._active[s3["run_id"]].task
    projects = await act.list_projects()
    ok = any(p["current_version"] >= 1 for p in projects)
    results.append(("CN-08 共同故事", ok, ""))

    print("C0 Chinese Evaluation")
    print("-" * 48)
    failed = 0
    for name, ok, detail in results:
        mark = "PASS" if ok else "FAIL"
        if not ok:
            failed += 1
        extra = f"  {detail}" if detail and not ok else ""
        print(f"{mark}  {name}{extra}")
    print("-" * 48)
    print(f"{len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run_all()))
