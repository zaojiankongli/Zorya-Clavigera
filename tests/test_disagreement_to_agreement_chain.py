"""规格 §3.2：分歧处理要能走完「澄清 → 形成约定 → 下次执行 → 按反馈修订」四步。"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.runtime.contributors import activity_agreements
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def activity(tmp_path: Path):
    engine = await create_engine(tmp_path / "disagreement-chain.db")
    await apply_migrations(engine)
    yield ActivityStore(engine)
    await dispose_engine(engine)


async def test_the_whole_disagreement_chain_runs_end_to_end(activity: ActivityStore) -> None:
    """两步之间没有断点：分歧还在，约定已经生效；修订之后只剩新的那一句。"""

    project = await activity.create_story(title="共读一本书", shared_goal="读完")
    project_id = project["project_id"]

    # 一：把两边各自的理解摆出来。
    disagreement = await activity.add_disagreement(
        project_id,
        topic="晚上要不要提醒",
        position="晚上十点以后不提醒更合适",
        actor="companion",
    )
    assert disagreement["status"] == "open"

    # 二：由这次澄清形成一条具体约定。
    agreement = await activity.propose_agreement(
        text_content="晚上十点以后不提醒", source="user", actor="user"
    )
    assert agreement["status"] == "active"

    # 三：下一轮相似情境里它真的进入提示词。
    line = await activity_agreements(activity, "")
    assert line is not None
    assert "晚上十点以后不提醒" in line

    # 四：收到反馈后修订，旧话离开提示词，分歧作为历史留下。
    revised = await activity.supersede_agreement(
        agreement["agreement_id"], new_text="晚上十一点以后不提醒"
    )
    assert revised["status"] == "superseded"
    assert revised["new_id"], "修订要指出它被哪一条替代，否则这条链断了"
    async with activity._engine.connect() as conn:  # noqa: SLF001 - 存储测试直查链
        from sqlalchemy import text as _text

        linked = (
            await conn.execute(
                _text(
                    "SELECT superseded_by, superseded_at FROM relationship_agreements "
                    "WHERE agreement_id = :id"
                ),
                {"id": agreement["agreement_id"]},
            )
        ).first()
    assert linked is not None
    assert linked[0] == revised["new_id"], "旧约定没有指回替代它的那一条"
    assert linked[1] is not None, "修订没有留下时间"
    revised_line = await activity_agreements(activity, "")
    assert revised_line is not None
    assert "晚上十一点以后不提醒" in revised_line
    assert "晚上十点以后不提醒" not in revised_line

    settled = await activity.settle_disagreement(
        project_id, disagreement["disagreement_id"], actor="user"
    )
    assert settled is True
    project_after = await activity.get_project(project_id)
    assert project_after is not None
    assert project_after["disagreements"][0]["status"] == "settled"


async def test_a_retired_agreement_cannot_be_retired_twice(activity: ActivityStore) -> None:
    """修订是链上的动作，不是可以反复点按的按钮。"""

    agreement = await activity.propose_agreement(text_content="睡前不看手机")
    assert (
        await activity.supersede_agreement(
            agreement["agreement_id"], new_text="十一点后静音"
        )
    )["status"] == "superseded"
    with pytest.raises(ValueError, match="active agreement not found"):
        await activity.supersede_agreement(
            agreement["agreement_id"], new_text="十二点后静音"
        )
