"""共同项目的那条时间线：取舍、未决问题与分歧，按时间排成一条线（P-58）。

面板原来把它们分成三份清单，**每一份都不带时间**。于是用户看不到「什么时候发生的」，也
看不到「推理是怎么一路走过来的」——一个在问题**之前**的决定，看起来和**之后**的一样。
「为什么在做这件事」因此没有答案：事实都在，只是没有顺序。

这一片把它们并成**一条线**（Core 排好序，界面只渲染）：每一行都带着自己那一行的
created_at。**没有新事实**——每一行都是项目已经持有的行。

本文件钉住：

- 线的顺序按**行自己的时间**（不是「现在」）；
- 每一行都带着它自己的 at（来源是那一行，不是重新盖的章）；
- 取舍那一行带着**理由**（面板原来只显示问题与选项，把理由丢了）；
- **版本不进这条线**（D2.3：作品本身在它自己的那一段里，先让人看见她做了什么）；
- 没有取舍也没有问题时，线是空的（不编一条出来）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.shared_project import (
    Decision,
    Disagreement,
    OpenQuestion,
    ProjectVersion,
    SharedProject,
)
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
PANEL = REPO / "shell" / "src" / "components" / "ProjectPanel.vue"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "timeline.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


def _project(**kwargs) -> SharedProject:
    """A project with a fixed timeline, so the order is a fact, not a clock."""
    base = {
        "project_id": "p-1",
        "title": "她的桌边短篇",
        "kind": "story",
        "status": "active",
        "current_version": 1,
        "shared_goal": "每周一篇小片段",
        "participant_roles": {},
        "waiting_on": None,
        "source_evidence_id": None,
        "revision": 1,
        "created_at": "2026-07-21T09:00:00+00:00",
        "updated_at": "2026-07-21T09:30:00+00:00",
    }
    base.update(kwargs)
    return SharedProject(**base)


def test_the_trail_is_ordered_by_each_rows_own_time() -> None:
    """The order IS the point: it is what "why" was missing."""
    project = _project(
        decisions=(
            Decision(
                decision_id="d-1",
                project_id="p-1",
                actor="companion",
                question="结尾选哪条线？",
                selected_option="保留开放式结尾",
                rationale="给下一次共同创作留入口",
                status="accepted",
                source_evidence_id=None,
                revision=1,
                created_at="2026-07-21T09:10:00+00:00",
            ),
        ),
        open_questions=(
            OpenQuestion(
                question_id="q-1",
                project_id="p-1",
                question="第二段会不会把节奏带快？",
                actor="companion",
                status="open",
                source_evidence_id=None,
                revision=1,
                created_at="2026-07-21T09:20:00+00:00",
            ),
        ),
        disagreements=(
            Disagreement(
                disagreement_id="g-1",
                project_id="p-1",
                topic="要不要留白",
                position="我更想留一段空白",
                actor="companion",
                status="open",
                source_evidence_id=None,
                revision=1,
                created_at="2026-07-21T09:05:00+00:00",
            ),
        ),
    )

    trail = project.timeline()
    assert [row["kind"] for row in trail] == ["disagreement", "decision", "question"], (
        "the trail is one order, oldest first"
    )
    assert [row["at"] for row in trail] == [
        "2026-07-21T09:05:00+00:00",
        "2026-07-21T09:10:00+00:00",
        "2026-07-21T09:20:00+00:00",
    ], "every row carries its OWN time"


def test_the_trail_carries_the_rationale() -> None:
    """The reason for the choice was in the row all along -- the panel dropped it."""
    project = _project(
        decisions=(
            Decision(
                decision_id="d-1",
                project_id="p-1",
                actor="companion",
                question="结尾选哪条线？",
                selected_option="保留开放式结尾",
                rationale="给下一次共同创作留入口",
                status="accepted",
                source_evidence_id=None,
                revision=1,
                created_at="2026-07-21T09:10:00+00:00",
            ),
        ),
    )
    row = project.timeline()[0]
    assert "保留开放式结尾" in row["text"]
    assert "给下一次共同创作留入口" in row["text"], (
        "the reason is the part that answers why"
    )
    assert row["who"] == "companion"


def test_the_versions_stay_out_of_the_trail() -> None:
    """D2.3: the work itself comes first, in its own section."""
    project = _project(
        versions=(
            ProjectVersion(
                artifact_id="a-1",
                project_id="p-1",
                version=1,
                content="她写的那一段",
                actor="companion",
                kind="story",
                status="completed",
                source_evidence_id=None,
                revision=1,
                created_at="2026-07-21T09:01:00+00:00",
            ),
        ),
    )
    assert project.timeline() == [], "the work is not a reasoning event"


def test_an_empty_project_has_an_empty_trail() -> None:
    """Nothing recorded means nothing shown -- the trail is never invented."""
    assert _project().timeline() == []


@pytest.mark.asyncio
async def test_the_trail_reads_the_projects_own_rows(engine) -> None:
    """Through the store: the trail is the project's rows, with their times."""
    activity = ActivityStore(engine)
    project = await activity.create_story(
        title="跨日故事",
        shared_goal="完成第一章",
        source_evidence_id="evidence:create",
    )
    project_id = project["project_id"]

    await activity.add_question(
        project_id,
        "结尾选择哪条线？",
        source_evidence_id="evidence:question",
    )
    await activity.add_decision(
        project_id,
        question="结尾选择哪条线？",
        selected_option="保留开放式结尾",
        rationale="给下一次共同创作留入口",
        source_evidence_id="evidence:decision",
    )

    detail = await activity.get_project(project_id)
    trail = detail["timeline"]
    assert len(trail) == 2, "the question and the decision are both on the trail"
    kinds = [row["kind"] for row in trail]
    assert sorted(kinds) == ["decision", "question"]
    times = [row["at"] for row in trail]
    assert times == sorted(times), "the trail is in time order"
    for row in trail:
        assert row["at"], "every row carries a time"
        assert row["text"], "every row carries a text"


def test_the_panel_shows_the_trail_with_its_clock() -> None:
    """The panel renders the trail, and it says WHEN."""
    source = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="project-timeline"' in source
    assert "走到这一步的经过" in source
    assert "clockOf(row.at)" in source, "the trail must show the time of each row"
    assert "timelineKindLabel" in source, "each row says what kind of event it is"

PANEL = Path(__file__).resolve().parents[1] / "shell" / "src" / "components" / "ProjectPanel.vue"


def _function_block(source: str, name: str) -> str:
    start = source.index("async function " + name)
    end = source.index("async function ", start + 1)
    return source[start:end]


def test_a_failed_step_history_read_says_so() -> None:
    """历史是附加的，但「一条都没有」是假话：清空可以，沉默不行。"""

    block = _function_block(PANEL.read_text(encoding="utf-8"), "loadStepHistory")
    assert "stepHistory.value = []" in block, "换了项目就该清空上一个项目的步骤"
    assert "步骤历史没能读出来" in block, "读失败没有任何提示"


def test_a_failed_citable_source_read_says_so() -> None:
    """选不中证据等于不能引用任何东西：空选择器会被读成「没有可引用的」。"""

    block = _function_block(PANEL.read_text(encoding="utf-8"), "loadCitableSources")
    assert "citableSources.value = []" in block
    assert "可引用的证据没能读出来" in block, "读失败没有任何提示"
