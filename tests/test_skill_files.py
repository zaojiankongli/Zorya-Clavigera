"""Skill files (H5): progressive disclosure + one learning entry point.

What must hold (spec: skill-system-20261012.md §2):

1. The file is the fact source: write/read round-trip, deleting the
   directory deactivates the skill.
2. The prompt index is bounded (id + name + one-line description, ≤8 rows)
   and never contains bodies.
3. skill_view is a low-risk auto tool; skill_write requires approval.
4. Damaged front-matter drops the entry (fail-soft), invalid ids are
   rejected (path safety).
5. Assembly pins: the real prompt registry carries the skills.index spec
   with a handler; the real tool registry carries both tools.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.capability.skill_files import (
    SkillFileStore,
    render_index_lines,
    valid_skill_id,
)
from sora.capability.tools import DEFAULT_TOOL_REGISTRY, ToolRuntime
from sora.runtime.prompt import DEFAULT_PROMPT_ASSEMBLY_REGISTRY
from sora.store import apply_migrations, create_engine, dispose_engine


def test_skill_id_validation() -> None:
    assert valid_skill_id("morning-brief")
    assert valid_skill_id("a1_b2")
    assert not valid_skill_id("Morning")
    assert not valid_skill_id("../escape")
    assert not valid_skill_id("")
    assert not valid_skill_id("x" * 65)


@pytest.mark.asyncio
async def test_write_read_roundtrip(tmp_path: Path) -> None:
    store = SkillFileStore(tmp_path / "skills")
    path = await store.write(
        skill_id="morning-brief",
        name="晨间简报",
        description="整理待办与一句问候",
        content="1. 查看待办\n2. 生成一句问候",
    )
    assert path.exists()
    body = await store.read("morning-brief")
    assert body is not None
    assert body.name == "晨间简报"
    assert body.description == "整理待办与一句问候"
    assert "查看待办" in body.content
    index = await store.index()
    assert [e.skill_id for e in index] == ["morning-brief"]


@pytest.mark.asyncio
async def test_deleting_directory_deactivates_skill(tmp_path: Path) -> None:
    store = SkillFileStore(tmp_path / "skills")
    await store.write(
        skill_id="evening",
        name="睡前总结",
        description="",
        content="回顾一天",
    )
    assert await store.index()
    import shutil

    shutil.rmtree(tmp_path / "skills" / "evening")
    assert await store.index() == []
    assert await store.read("evening") is None


@pytest.mark.asyncio
async def test_damaged_front_matter_drops_entry(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    (root / "broken").mkdir(parents=True)
    # No front-matter at all: unparsable, must not poison the index.
    (root / "broken" / "SKILL.md").write_text("只有正文，没有头部", encoding="utf-8")
    (root / "fine").mkdir(parents=True)
    (root / "fine" / "SKILL.md").write_text(
        "---\nname: 好的\ndescription: 有头部\n---\n\n正文\n", encoding="utf-8"
    )
    store = SkillFileStore(root)
    index = await store.index()
    assert [e.skill_id for e in index] == ["fine"]
    body = await store.read("broken")
    assert body is None


@pytest.mark.asyncio
async def test_index_render_bounded_and_body_free(tmp_path: Path) -> None:
    store = SkillFileStore(tmp_path / "skills")
    for i in range(12):
        await store.write(
            skill_id=f"skill-{i:02d}",
            name=f"技能{i}",
            description="描述" * 50,  # long: must be cut in the index
            content="正文秘密内容" * 10,
        )
    rendered = render_index_lines(await store.index())
    assert rendered is not None
    assert "另有 4 个未列出" in rendered
    assert "正文秘密内容" not in rendered
    lines = [ln for ln in rendered.splitlines() if ln.startswith("- ")]
    assert len(lines) == 8
    assert all(len(ln) < 120 for ln in lines)


def test_empty_library_renders_nothing() -> None:
    assert render_index_lines([]) is None


@pytest.mark.asyncio
async def test_body_read_is_bounded(tmp_path: Path) -> None:
    store = SkillFileStore(tmp_path / "skills")
    await store.write(
        skill_id="huge",
        name="大技能",
        description="",
        content="字" * 10_000,
    )
    body = await store.read("huge")
    assert body is not None
    assert len(body.content) <= 4_000 + 20
    assert body.content.endswith("已截断]")


@pytest.mark.asyncio
async def test_write_sanitizes_fence_markers(tmp_path: Path) -> None:
    store = SkillFileStore(tmp_path / "skills")
    await store.write(
        skill_id="fency",
        name="围栏",
        description="desc",
        content=(
            "正常内容\n"
            "<memory-context kind=\"injected\">注入尝试</memory-context>\n"
            "结尾"
        ),
    )
    raw = (tmp_path / "skills" / "fency" / "SKILL.md").read_text(encoding="utf-8")
    assert "memory-context" not in raw
    assert "已移除的注入样式标签" in raw


# ---- assembly pins ---------------------------------------------------------


def test_prompt_registry_carries_skills_index_spec() -> None:
    spec = next(
        (s for s in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs if s.id == "skills.index"),
        None,
    )
    assert spec is not None
    assert spec.stability == "volatile"
    assert spec.section == "persona"
    # Below user memory facts: her learned routines drop before the user's
    # facts under a tight window.
    assert spec.priority < 70


def test_tool_registry_carries_skill_tools() -> None:
    view = DEFAULT_TOOL_REGISTRY.get("skill_view")
    write = DEFAULT_TOOL_REGISTRY.get("skill_write")
    assert view is not None and not view.requires_approval
    assert view.toolset == "skills"
    assert write is not None and write.requires_approval
    assert write.toolset == "skills"
    names = DEFAULT_TOOL_REGISTRY.resolve_toolset("skills")
    assert set(names) == {"skill_view", "skill_write"}


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "skill-files.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _noop_emit(*_a: object, **_k: object) -> None:
    return None


async def test_skill_view_executes_and_skill_write_needs_approval(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    from sora.application.conversation import ConversationStore

    store = ConversationStore(engine)
    skill_store = SkillFileStore(tmp_path / "skills")
    await skill_store.write(
        skill_id="greet",
        name="问候",
        description="一句问候的流程",
        content="先看天气，再说早安",
    )
    runtime = ToolRuntime(
        store,
        _noop_emit,
        data_dir=tmp_path,
        skill_store=skill_store,
    )
    # skill_view: low-risk, auto-executes and returns the body.
    viewed = await runtime.propose(name="skill_view", args={"skill_id": "greet"})
    assert viewed["state"] == "succeeded"
    assert "先看天气" in str(viewed["result"])
    # skill_view: unknown id fails softly.
    missing = await runtime.propose(name="skill_view", args={"skill_id": "nope"})
    assert missing["state"] == "succeeded"  # tool ran; the payload carries the miss
    assert "not found" in str(missing["result"])
    # skill_write: approval-gated; nothing on disk until approved.
    proposed = await runtime.propose(
        name="skill_write",
        args={"skill_id": "learned", "name": "新技能", "content": "第一步…"},
    )
    assert proposed["state"] == "proposed"
    assert proposed["requires_approval"] is True
    assert not (tmp_path / "skills" / "learned" / "SKILL.md").exists()
    approved = await runtime.approve(proposed["operation_id"])
    assert approved["state"] == "succeeded"
    assert (tmp_path / "skills" / "learned" / "SKILL.md").exists()
    body = await skill_store.read("learned")
    assert body is not None and "第一步" in body.content


async def test_controller_binds_skills_index_handler(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """The real RunController carries a skills.index handler bound to the store."""

    from sora.application.conversation import ConversationStore
    from sora.runtime.runs import RunController

    class _Offline:
        profile_id = "offline"
        supports_tools = False

        async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
            yield {"text": "好", "done": True}

    skill_store = SkillFileStore(tmp_path / "skills")
    await skill_store.write(
        skill_id="brief", name="简报", description="早上用", content="流程正文"
    )
    controller = RunController(
        ConversationStore(engine),
        _Offline(),
        emit=_noop_emit,
        skill_store=skill_store,
    )
    assert "skills.index" in controller._prompt_handlers
    fragment = await controller._prompt_handlers["skills.index"]("早")
    assert fragment is not None
    assert "- brief：简报——早上用" in fragment
    assert "流程正文" not in fragment  # body never rides the prompt


# ---------------------------------------------------------------------------
# A-1: the two fact sources meet (capability-skill-growth-v1 §2/§7)
#
# SkillFileStore answers "how does she do this"; SkillGrowthStore answers "may
# she claim she can". Before this bridge, a skill written through skill_write
# produced no `capabilities` row at all, so claim_can_do() was permanently
# False for anything she learned -- the learned-skill half of the spec was
# unreachable, not merely unpopulated.
# ---------------------------------------------------------------------------


async def test_learned_skill_becomes_addressable_in_the_ledger(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """skill_write registers the skill so competence can ever be earned."""
    from sora.application.conversation import ConversationStore
    from sora.capability.skills import SkillGrowthStore, skill_capability_name

    ledger = SkillGrowthStore(engine)
    skill_store = SkillFileStore(tmp_path / "skills")
    runtime = ToolRuntime(
        ConversationStore(engine),
        _noop_emit,
        data_dir=tmp_path,
        skills=ledger,
        skill_store=skill_store,
    )
    # Negative control: nothing is addressable before the write.
    assert await ledger.capability_for_skill("morning-brief") is None
    assert await ledger.claim_can_do(skill_capability_name("morning-brief")) is False

    proposed = await runtime.propose(
        name="skill_write",
        args={"skill_id": "morning-brief", "name": "晨间简报", "content": "1. 看待办"},
    )
    approved = await runtime.approve(proposed["operation_id"])
    assert approved["state"] == "succeeded"
    payload = approved["result"]
    assert payload["capability"]["name"] == "skill:morning-brief"
    assert payload["capability"]["created"] is True

    row = await ledger.capability_for_skill("morning-brief")
    assert row is not None and row["status"] == "disabled"

    # Honesty gate intact: addressable is not the same as claimable. A fresh
    # skill is disabled, and even enabled it needs trials (CLAIM_THRESHOLD).
    assert await ledger.capability_enabled("skill:morning-brief") is False
    assert await ledger.claim_can_do("skill:morning-brief") is False


async def test_ledger_bridge_is_idempotent_across_rewrites(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """Re-learning a skill re-points the row; it never accumulates duplicates."""
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    for attempt in range(3):
        result = await ledger.upsert_skill_capability(skill_id="daily-note")
        assert result["created"] is (attempt == 0)
    rows = [r for r in await ledger.list_capabilities() if r["name"] == "skill:daily-note"]
    assert len(rows) == 1, "a re-saved skill must not grow the capability table"


async def test_trials_can_now_raise_a_learned_skills_competence(
    engine: AsyncEngine,
) -> None:
    """The point of the bridge: a learned skill can climb to a claimable state."""
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    registered = await ledger.upsert_skill_capability(skill_id="brew-tea")
    cid = registered["capability_id"]

    # Learning alone never earns the claim.
    assert await ledger.claim_can_do(cid) is False

    await ledger.set_status(cid, "enabled")
    assert await ledger.claim_can_do(cid) is False, "enabled without trials is not competence"

    # Successes move confidence (+0.15 from a 0.5 prior); the threshold is 0.6.
    await ledger.record_trial(capability_id=cid, outcome="success")
    assert await ledger.claim_can_do(cid) is True

    # And failure walks it back -- competence is calibrated, not latched.
    for _ in range(3):
        await ledger.record_trial(capability_id=cid, outcome="fail")
    assert await ledger.claim_can_do(cid) is False


async def test_set_status_by_name_retargets_shared_rows(engine: AsyncEngine) -> None:
    """Drift decisions read at the same granularity as the visibility gate."""
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    await ledger.upsert_skill_capability(skill_id="weather-brief")
    await ledger.set_status_by_name("skill:weather-brief", "enabled")
    assert await ledger.capability_enabled("skill:weather-brief") is True

    await ledger.set_status_by_name("skill:weather-brief", "deprecated")
    assert await ledger.capability_enabled("skill:weather-brief") is False

    # Touching nothing is a legitimate answer and must stay visible.
    assert await ledger.set_status_by_name("skill:never-registered", "enabled") == 0


# ---------------------------------------------------------------------------
# A-2: real outcomes move competence (§7/§12)
#
# record_trial existed with no production caller, so confidence never moved for
# anything. These pin the mapping AND its refusals -- the refusals are the part
# that keeps competence a claim about ability rather than about luck.
# ---------------------------------------------------------------------------


def test_activity_outcome_mapping_is_declared_and_closed() -> None:
    from sora.capability.skills import UnmappableOutcomeError, trial_outcome_for

    assert trial_outcome_for("artifact_created") == "success"
    assert trial_outcome_for("no_meaningful_progress") == "fail"

    # `blocked` is the world refusing, not her failing. Counting an external
    # constraint as a failure is how competence under-rates itself for reasons
    # that were never hers.
    with pytest.raises(UnmappableOutcomeError):
        trial_outcome_for("blocked")

    # The four §12 classes no consumer can decide yet must refuse, not guess.
    undecidable_kinds = (
        "knowledge_candidate",
        "question_opened",
        "goal_progress",
        "goal_completed",
    )
    for undecidable in undecidable_kinds:
        with pytest.raises(UnmappableOutcomeError):
            trial_outcome_for(undecidable)

    with pytest.raises(UnmappableOutcomeError):
        trial_outcome_for("not-a-real-outcome")


async def test_real_activity_outcomes_move_competence(engine: AsyncEngine) -> None:
    """Successes raise confidence, failures lower it, blocked does neither."""
    from sora.capability.skills import SkillGrowthStore, UnmappableOutcomeError

    ledger = SkillGrowthStore(engine)
    reg = await ledger.upsert_skill_capability(skill_id="summarise")
    cid = reg["capability_id"]
    await ledger.set_status(cid, "enabled")

    assert await ledger.competence(cid) is None, "no trials means no measured competence"

    await ledger.record_activity_outcome(capability_id=cid, activity_outcome="artifact_created")
    after_success = await ledger.competence(cid)
    assert after_success == pytest.approx(0.65), "0.5 prior + 0.15 success"
    assert await ledger.claim_can_do(cid) is True

    # A blocked attempt is not evidence about her: confidence must not move.
    with pytest.raises(UnmappableOutcomeError):
        await ledger.record_activity_outcome(capability_id=cid, activity_outcome="blocked")
    assert await ledger.competence(cid) == after_success, "blocked must not score"

    await ledger.record_activity_outcome(
        capability_id=cid, activity_outcome="no_meaningful_progress"
    )
    assert await ledger.competence(cid) == pytest.approx(0.45)
    assert await ledger.claim_can_do(cid) is False, "failure walks the claim back"


async def test_competence_is_clamped_to_unit_interval(engine: AsyncEngine) -> None:
    """Repeated outcomes saturate at 0/1 instead of drifting out of range."""
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    cid = (await ledger.upsert_skill_capability(skill_id="tidy"))["capability_id"]
    for _ in range(20):
        await ledger.record_activity_outcome(capability_id=cid, activity_outcome="artifact_created")
    assert await ledger.competence(cid) == 1.0
    for _ in range(40):
        await ledger.record_activity_outcome(
            capability_id=cid, activity_outcome="no_meaningful_progress"
        )
    assert await ledger.competence(cid) == 0.0


# ---------------------------------------------------------------------------
# A-3: drift suspends (§10)
#
# §10 names "工具 schema 变化" as a condition that must push a skill to
# degraded/suspended, and §4 pins a capability manifest hash into every step.
# Neither was checkable: `version` was a hand-written string nothing compared
# against the live declaration.
# ---------------------------------------------------------------------------


def test_fingerprint_is_canonical_and_stable() -> None:
    from sora.capability.skills import NO_PARAMETERS_FINGERPRINT, fingerprint_parameters

    schema = {"type": "object", "properties": {"a": {"type": "string"}}}
    # Key order and separators are formatting, not contract.
    assert fingerprint_parameters({"b": 1, "a": 2}) == fingerprint_parameters({"a": 2, "b": 1})
    assert fingerprint_parameters(schema) == fingerprint_parameters(
        {"properties": {"a": {"type": "string"}}, "type": "object"}
    )
    # A real contract change must move it.
    assert fingerprint_parameters(schema) != fingerprint_parameters(
        {"type": "object", "properties": {"a": {"type": "integer"}}}
    )
    # Absent schema is a real shape and must be distinguishable from "recorded
    # a schema and it differed" -- hence a word, not "" (see the regression
    # test below for why "" was actively harmful).
    assert fingerprint_parameters(None) == fingerprint_parameters({}) == NO_PARAMETERS_FINGERPRINT
    assert fingerprint_parameters(schema) != NO_PARAMETERS_FINGERPRINT
    assert NO_PARAMETERS_FINGERPRINT != ""


def test_drift_never_suspends_a_capability_that_was_never_verified() -> None:
    """"Never recorded" and "declared nothing" both mean no drift.

    Backfilling would suspend every pre-migration capability on first read --
    a mass revocation dressed up as a safety check. The same argument covers a
    capability that declared no parameters: it was never verified *against
    anything*, so there is nothing it could have drifted from.
    """
    from sora.capability.skills import NO_PARAMETERS_FINGERPRINT, capability_drift

    assert capability_drift(recorded=None, current="anything") is False
    assert capability_drift(recorded=None, current=None) is False
    # The state `skill_write` actually produces (parameters=None stored).
    assert capability_drift(recorded=NO_PARAMETERS_FINGERPRINT, current="anything") is False
    assert capability_drift(recorded=NO_PARAMETERS_FINGERPRINT, current=None) is False
    assert capability_drift(recorded="abc", current="abc") is False
    assert capability_drift(recorded="abc", current="xyz") is True
    # A declared contract that vanished is a change, not a reason to keep
    # claiming the old one still holds.
    assert capability_drift(recorded="abc", current=None) is True
    assert capability_drift(recorded="abc", current=NO_PARAMETERS_FINGERPRINT) is True


def test_a_learned_skill_is_not_suspended_by_its_first_schema_check() -> None:
    """Regression: a learned skill must not be revoked for having declared nothing.

    `skill_write` stores `fingerprint_parameters(None)`. While that was `""`,
    `capability_drift(recorded="")` was True, so the first `revalidate_schema`
    against any real tool schema reported drift and disabled a skill that had
    never been verified against anything -- a false revocation, produced by the
    very check written to prevent unjustified claims. The old assertions in
    this file encoded that behaviour, which is why nothing caught it.
    """
    from sora.capability.skills import NO_PARAMETERS_FINGERPRINT, fingerprint_parameters

    # The stored value for a capability saved without parameters.
    assert fingerprint_parameters(None) == NO_PARAMETERS_FINGERPRINT
    assert NO_PARAMETERS_FINGERPRINT != "", "must not collide with a real-but-empty schema hash"


async def test_learned_skill_survives_a_schema_check_but_real_drift_still_suspends(
    engine: AsyncEngine,
) -> None:
    """The end-to-end consequence, through the real store.

    Both halves matter: the false revocation must be gone, AND genuine drift
    must still suspend -- a fix that simply never reported drift would pass the
    first half and fail the second.
    """
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    reg = await ledger.upsert_skill_capability(skill_id="saved-without-params")
    cid = reg["capability_id"]
    await ledger.set_status(cid, "enabled")
    assert await ledger.capability_enabled("skill:saved-without-params") is True

    # No parameters were ever declared, so checking against a real schema must
    # NOT be read as a change.
    first = await ledger.revalidate_schema(
        capability_id=cid, parameters={"type": "object", "properties": {"x": {"type": "string"}}}
    )
    assert first["drifted"] is False, "declaring nothing is not a schema change"
    assert first["status"] == "enabled"
    assert await ledger.capability_enabled("skill:saved-without-params") is True

    # Once a real schema IS recorded, a genuine change must still suspend.
    await ledger.upsert_skill_capability(
        skill_id="saved-without-params", parameters={"type": "object"}
    )
    same = await ledger.revalidate_schema(capability_id=cid, parameters={"type": "object"})
    assert same["drifted"] is False and same["status"] == "enabled"

    moved = await ledger.revalidate_schema(capability_id=cid, parameters={"type": "array"})
    assert moved["drifted"] is True and moved["status"] == "disabled"
    assert await ledger.capability_enabled("skill:saved-without-params") is False


# ---------------------------------------------------------------------------
# §15 acceptance: "用户可以查看、禁用和删除每个技能"
#
# Only "view" (skill.list) existed. There was no store method to remove a
# skill and no IPC command to disable or delete one, so a learned skill was
# permanent from the moment it was saved.
# ---------------------------------------------------------------------------


class _Ctx:
    """Minimal CoreContext stand-in: the two attributes the skill handlers read.

    Deliberately not the real CoreContext -- these tests are about the handler
    contract (what it answers, and that it refuses bad ids), and pulling in the
    whole context would make the test depend on assembly it does not exercise.
    """

    def __init__(self, skills: object, skill_store: SkillFileStore) -> None:
        self.skills = skills
        self.skill_store = skill_store


async def test_delete_removes_the_whole_skill_directory(tmp_path: Path) -> None:
    """The directory goes, not just SKILL.md.

    A skill is a directory that happens to contain SKILL.md; leaving siblings
    behind would make index() skip the directory while its contents linger --
    neither present nor gone.
    """
    store = SkillFileStore(tmp_path / "skills")
    await store.write(skill_id="tea", name="泡茶", description="d", content="1. 烧水")
    (tmp_path / "skills" / "tea" / "notes.txt").write_text("sibling", encoding="utf-8")
    assert (tmp_path / "skills" / "tea").is_dir()

    assert await store.delete("tea") is True
    assert not (tmp_path / "skills" / "tea").exists(), "sibling file survived the delete"
    assert await store.index() == []


async def test_delete_is_idempotent_and_refuses_escaping_ids(tmp_path: Path) -> None:
    """Deleting is the one destructive path, so the fence is checked here too."""
    store = SkillFileStore(tmp_path / "skills")
    await store.write(skill_id="tea", name="n", description="", content="c")

    for bad in ("../evil", "a/b", "..", "UPPER", ""):
        with pytest.raises(ValueError):
            await store.delete(bad)
    # Nothing escaped, and a legal id is still deletable.
    assert (tmp_path / "skills" / "tea").is_dir()
    assert await store.delete("tea") is True
    assert await store.delete("tea") is False, "second delete removes nothing"


async def test_retire_skill_capability_takes_the_evidence_with_it(
    engine: AsyncEngine,
) -> None:
    """A re-learn of the same id must start from zero evidence.

    Keeping trials/competence would let her re-save a skill and instantly appear
    to have re-earned a verdict she never re-demonstrated.
    """
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    reg = await ledger.upsert_skill_capability(skill_id="tea")
    cid = reg["capability_id"]
    await ledger.set_status(cid, "enabled")
    await ledger.record_activity_outcome(capability_id=cid, activity_outcome="artifact_created")
    assert await ledger.claim_can_do(cid) is True

    out = await ledger.retire_skill_capability("tea")
    assert out == {"skill_id": "tea", "name": "skill:tea", "removed": 1, "found": True}
    assert await ledger.capability_for_skill("tea") is None
    assert await ledger.list_capabilities() == []
    assert await ledger.competence(cid) is None, "the old confidence survived retirement"

    # Unknown id: nothing removed, and it says so rather than implying success.
    again = await ledger.retire_skill_capability("tea")
    assert again["found"] is False and again["removed"] == 0

    # Re-learning starts clean.
    relearned = await ledger.upsert_skill_capability(skill_id="tea")
    assert relearned["created"] is True
    assert await ledger.claim_can_do(relearned["capability_id"]) is False


async def test_skill_disable_keeps_the_file_but_closes_the_claim(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """Disable is not delete: she can still read it, she just cannot claim it."""
    from sora.capability.skills import SkillGrowthStore
    from sora.ipc.handlers.inner import skill_disable
    from sora.protocol import CommandType, Envelope

    ledger = SkillGrowthStore(engine)
    store = SkillFileStore(tmp_path / "skills")
    await store.write(skill_id="tea", name="泡茶", description="", content="1. 烧水")
    reg = await ledger.upsert_skill_capability(skill_id="tea")
    await ledger.set_status(reg["capability_id"], "enabled")
    await ledger.record_activity_outcome(
        capability_id=reg["capability_id"], activity_outcome="artifact_created"
    )
    assert await ledger.claim_can_do(reg["capability_id"]) is True

    ctx = _Ctx(ledger, store)
    env = Envelope(type=CommandType.SKILL_DISABLE.value, payload={"skill_id": "tea"})
    got = (await skill_disable(ctx, env)).payload
    assert got["applied"] is True and got["updated"] == 1
    assert (tmp_path / "skills" / "tea" / "SKILL.md").exists(), "disable must not delete"
    assert await ledger.claim_can_do(reg["capability_id"]) is False
    assert await store.read("tea") is not None, "the procedure is still readable"

    # A name that is not registered is a no-op and must not look like success.
    miss = Envelope(type=CommandType.SKILL_DISABLE.value, payload={"skill_id": "never-learned"})
    miss_out = (await skill_disable(ctx, miss)).payload
    assert miss_out["applied"] is False and miss_out["updated"] == 0


async def test_skill_delete_removes_both_halves_and_reports_what_it_did(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """File and ledger row must go together, or the list lies either way."""
    from sora.capability.skills import SkillGrowthStore
    from sora.ipc.handlers.inner import skill_delete
    from sora.protocol import CommandType, Envelope

    ledger = SkillGrowthStore(engine)
    store = SkillFileStore(tmp_path / "skills")
    await store.write(skill_id="tea", name="泡茶", description="", content="1. 烧水")
    await ledger.upsert_skill_capability(skill_id="tea")
    ctx = _Ctx(ledger, store)

    env = Envelope(type=CommandType.SKILL_DELETE.value, payload={"skill_id": "tea"})
    out = (await skill_delete(ctx, env)).payload
    assert out["file_removed"] is True
    assert out["capability_removed"] == 1
    assert out["deleted"] is True
    assert not (tmp_path / "skills" / "tea").exists()
    assert await ledger.list_capabilities() == []

    # Second delete: nothing was there, so it must not claim a deletion.
    again = (await skill_delete(ctx, env)).payload
    assert again["deleted"] is False

    # Invalid ids are refused before touching the filesystem.
    for bad in ("../evil", "a/b", ""):
        bad_env = Envelope(type=CommandType.SKILL_DELETE.value, payload={"skill_id": bad})
        reply = await skill_delete(ctx, bad_env)
        assert reply.type == "error", f"{bad!r} was not refused"


async def test_schema_change_suspends_and_closes_the_gate(engine: AsyncEngine) -> None:
    """The end-to-end §10 behaviour: drift disables, and the gate follows."""
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    schema = {"type": "object", "properties": {"city": {"type": "string"}}}
    reg = await ledger.upsert_skill_capability(skill_id="weather", parameters=schema)
    cid = reg["capability_id"]
    await ledger.set_status(cid, "enabled")
    assert await ledger.capability_enabled("skill:weather") is True

    # Unchanged declaration: still enabled, and the reading says so explicitly.
    same = await ledger.revalidate_schema(capability_id=cid, parameters=schema)
    assert same["known"] is True and same["drifted"] is False
    assert same["status"] == "enabled"

    # The tool's contract moved: the skill must stop being usable this turn.
    moved = await ledger.revalidate_schema(
        capability_id=cid,
        parameters={"type": "object", "properties": {"locale": {"type": "string"}}},
    )
    assert moved["drifted"] is True and moved["status"] == "disabled"
    assert await ledger.capability_enabled("skill:weather") is False, "gate must fail closed"


async def test_revalidate_unknown_capability_is_not_a_verdict(engine: AsyncEngine) -> None:
    """An unknown id reports `known: False`; it is not reported as healthy."""
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    reading = await ledger.revalidate_schema(capability_id="does-not-exist", parameters={})
    assert reading["known"] is False
    assert reading["drifted"] is False
    assert reading["status"] is None


# ---------------------------------------------------------------------------
# Reachability: the ledger must be readable, not just writable.
#
# The round-1 methods were correct but four of the five had no caller at all --
# `list_capabilities` returned only `status`, so an operator could not tell
# "no trials yet" from "trials went badly" from "never verified". That is the
# difference the ledger exists to record, and it was invisible.
# ---------------------------------------------------------------------------


async def test_list_capabilities_reports_confidence_and_the_claim_verdict(
    engine: AsyncEngine,
) -> None:
    from sora.capability.skills import CLAIM_THRESHOLD, SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    # Four states that a status-only list would collapse into two.
    never = await ledger.upsert_skill_capability(skill_id="never-tried")
    proven = await ledger.upsert_skill_capability(skill_id="proven")
    flunked = await ledger.upsert_skill_capability(skill_id="flunked")
    for cid in (proven["capability_id"], flunked["capability_id"]):
        await ledger.set_status(cid, "enabled")
    await ledger.record_activity_outcome(
        capability_id=proven["capability_id"], activity_outcome="artifact_created"
    )
    await ledger.record_activity_outcome(
        capability_id=flunked["capability_id"], activity_outcome="no_meaningful_progress"
    )
    plain = await ledger.register_capability(name="plain", enabled=True)

    rows = {r["name"]: r for r in await ledger.list_capabilities()}
    assert rows[never["name"]]["confidence"] is None, "unmeasured is not zero"
    assert rows[never["name"]]["can_claim"] is False
    assert rows[proven["name"]]["confidence"] == pytest.approx(0.65)
    assert rows[proven["name"]]["can_claim"] is True
    assert rows[flunked["name"]]["confidence"] < CLAIM_THRESHOLD
    assert rows[flunked["name"]]["can_claim"] is False, "enabled is not the same as claimable"
    # A capability with no competence_profiles row at all (LEFT JOIN path).
    assert rows[plain["name"]]["confidence"] is None
    assert rows[plain["name"]]["can_claim"] is False


async def test_list_verdict_agrees_with_claim_can_do_for_every_row(engine: AsyncEngine) -> None:
    """The list is a projection, so it must never disagree with the method.

    A bulk view that drifts from the single-row verdict is worse than no view:
    it would be believed at a glance and wrong in exactly the interesting cases.
    """
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    a = await ledger.upsert_skill_capability(skill_id="a")
    b = await ledger.upsert_skill_capability(skill_id="b")
    await ledger.set_status(b["capability_id"], "enabled")
    await ledger.record_activity_outcome(
        capability_id=b["capability_id"], activity_outcome="artifact_created"
    )
    await ledger.register_capability(name="c", enabled=True)
    await ledger.register_capability(name="d", enabled=False)
    assert a["capability_id"] != b["capability_id"]

    rows = await ledger.list_capabilities()
    assert len(rows) == 4, "one row per capability, no join fan-out"
    for row in rows:
        assert row["can_claim"] == await ledger.claim_can_do(row["capability_id"]), row["name"]


async def test_capability_for_skill_carries_the_same_reading(engine: AsyncEngine) -> None:
    """`skill_write`'s return is the first thing a caller sees; it must be honest.

    Before this, the payload said only ``status: disabled`` -- which reads as
    "revoked" when the truth is "learned, not yet measured".
    """
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    fresh = await ledger.upsert_skill_capability(skill_id="just-learned")
    row = await ledger.capability_for_skill("just-learned")
    assert row is not None
    assert row["capability_id"] == fresh["capability_id"]
    assert row["confidence"] is None
    assert row["can_claim"] is False

    await ledger.set_status(fresh["capability_id"], "enabled")
    await ledger.record_activity_outcome(
        capability_id=fresh["capability_id"], activity_outcome="artifact_created"
    )
    after = await ledger.capability_for_skill("just-learned")
    assert after is not None and after["can_claim"] is True
    assert after["confidence"] == pytest.approx(0.65)


async def test_list_capabilities_is_one_query_regardless_of_row_count(
    engine: AsyncEngine,
) -> None:
    """No N+1: the LEFT JOIN must be one statement for the whole list."""
    from sqlalchemy import event

    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    for i in range(12):
        reg = await ledger.upsert_skill_capability(skill_id=f"skill-{i:02d}")
        await ledger.set_status(reg["capability_id"], "enabled")
        await ledger.record_activity_outcome(
            capability_id=reg["capability_id"], activity_outcome="artifact_created"
        )

    counter = {"n": 0}

    def _count(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        counter["n"] += 1

    event.listen(engine.sync_engine, "before_cursor_execute", _count)
    try:
        rows = await ledger.list_capabilities()
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _count)
    assert len(rows) == 12
    assert counter["n"] == 1, f"expected a single statement, saw {counter['n']}"


# ---------------------------------------------------------------------------
# §6 step 7: a skill reaches `enabled` only with BOTH a competence threshold
# AND user enablement. Only the threshold half existed, so every learned skill
# stayed disabled forever and the lifecycle stalled at "draft".
# ---------------------------------------------------------------------------


async def test_user_enablement_admits_a_skill_without_faking_competence(
    engine: AsyncEngine,
) -> None:
    """The two halves are independent, and enabling is not a competence claim.

    §7: "不能因模型知道步骤就说自己会." If the user's click alone flipped
    ``can_claim``, it would manufacture exactly that claim. So enabling an
    unpractised skill must read ``enabled`` AND ``can_claim=False``.
    """
    from sora.capability.skills import CLAIM_THRESHOLD, SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    reg = await ledger.upsert_skill_capability(skill_id="tea")
    cid = reg["capability_id"]
    assert await ledger.claim_can_do(cid) is False, "a fresh skill is not claimable"

    on = await ledger.set_skill_enabled("tea", enabled=True)
    assert on["applied"] is True and on["enabled"] is True
    assert await ledger.capability_enabled("skill:tea") is True
    assert on["confidence"] is None
    assert on["can_claim"] is False, "the click must not manufacture a claim"
    assert on["needs_practice"] is True, "and the reply must say why"
    assert await ledger.claim_can_do(cid) is False

    # Real successes are what move competence, and only then does the claim open.
    for _ in range(2):
        await ledger.record_activity_outcome(
            capability_id=cid, activity_outcome="artifact_created"
        )
    conf = await ledger.competence(cid)
    assert conf is not None and conf >= CLAIM_THRESHOLD
    assert await ledger.claim_can_do(cid) is True

    # Withdrawing closes the claim even though confidence stays high -- the user
    # gate and the evidence gate are separate, and either one can veto.
    off = await ledger.set_skill_enabled("tea", enabled=False)
    assert off["applied"] is True and off["can_claim"] is False
    assert off["needs_practice"] is False, "disabled is not 'needs practice'"
    assert await ledger.claim_can_do(cid) is False
    assert await ledger.competence(cid) == conf, "disabling must not erase evidence"


async def test_enable_reports_a_no_op_instead_of_a_false_success(
    engine: AsyncEngine,
) -> None:
    """Enabling something never registered is not a success."""
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    out = await ledger.set_skill_enabled("never-learned", enabled=True)
    assert out["applied"] is False and out["updated"] == 0
    assert out["can_claim"] is False
    # P-360: `needs_practice` is TRUE here, and that is ambiguous rather than wrong:
    # there is no capability row at all, so "she needs to practise it" reads oddly next
    # to "nothing was registered". Nothing in the product renders this field yet (the
    # shell does not read it), so this assertion PINS the current behaviour instead of
    # endorsing it -- the person who builds the surface that shows it should decide what
    # the combination means. See docs/compose/spec/skills-reachability-20261029.md.
    assert out["needs_practice"] is True


async def test_skill_enable_and_disable_are_symmetric_ipc_commands(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """Both directions go through one code path, so they cannot drift apart."""
    from sora.capability.skills import SkillGrowthStore
    from sora.ipc.handlers.inner import skill_disable, skill_enable
    from sora.protocol import CommandType, Envelope

    ledger = SkillGrowthStore(engine)
    store = SkillFileStore(tmp_path / "skills")
    await store.write(skill_id="tea", name="泡茶", description="", content="1. 烧水")
    await ledger.upsert_skill_capability(skill_id="tea")
    ctx = _Ctx(ledger, store)

    on = Envelope(type=CommandType.SKILL_ENABLE.value, payload={"skill_id": "tea"})
    got = (await skill_enable(ctx, on)).payload
    assert got["enabled"] is True and got["applied"] is True
    assert got["can_claim"] is False
    assert await ledger.capability_enabled("skill:tea") is True

    off = Envelope(type=CommandType.SKILL_DISABLE.value, payload={"skill_id": "tea"})
    back = (await skill_disable(ctx, off)).payload
    assert back["enabled"] is False and back["applied"] is True
    assert await ledger.capability_enabled("skill:tea") is False

    # Disable must not delete: the procedure is still readable afterwards.
    assert await store.read("tea") is not None

    for bad in ("../evil", "a/b", ""):
        env = Envelope(type=CommandType.SKILL_ENABLE.value, payload={"skill_id": bad})
        assert (await skill_enable(ctx, env)).type == "error", f"{bad!r} was not refused"


# ---------------------------------------------------------------------------
# §10: "连续失败" → suspended. Competence already fell with each failure, but
# falling is not suspending: confidence decays asymptotically and never crosses
# a line on its own, so an enabled skill could be claimed through an unbounded
# run of failures as long as the average held up.
# ---------------------------------------------------------------------------


async def test_the_failure_streak_orders_by_insertion_not_by_random_id(
    engine: AsyncEngine,
) -> None:
    """A tied timestamp must fall back to insertion order, not to a random id.

    `_utc_now()` returns the *same* value for back-to-back calls (measured: five
    calls, one distinct value), so trials recorded quickly share a `created_at`.
    The query used to break that tie with `trial_id DESC` -- and `trial_id` is a
    random UUID, so "newest first" was really "highest random string first".

    The damage is a wrong streak, not just an unstable one. With insertion order
    `fail, success, fail` the true streak is 1; ordering the tied rows by uuid
    can visit them `fail, fail, success` and count 2 -- revoking a skill one
    failure early. Measured over 2000 random uuid draws, the old tiebreak gives
    the wrong streak **65.5%** of the time.

    **This test drives the real schema directly rather than `record_trial`.**
    The store generates its own uuids, so a store-level test only hits the bad
    ordering by luck -- an earlier version of this test passed on BOTH
    orderings and therefore proved nothing. Inserting chosen ids makes the tie
    adversarial by construction, which is the only way to pin a tiebreak bug.
    """
    from sqlalchemy import text as sa_text

    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    reg = await ledger.upsert_skill_capability(skill_id="streak")
    cid = reg["capability_id"]

    # Adversarial ids: lexical DESC order is ['e4c8', 'b9f2', '0a17'], i.e. it
    # visits the FIRST trial second -- hiding the success behind a failure.
    # Insertion order is b9f2, 0a17, e4c8 = fail, success, fail.
    same_instant = "2026-10-17T17:12:59.545325+00:00"
    rows = [("b9f2", "fail"), ("0a17", "success"), ("e4c8", "fail")]
    async with engine.begin() as conn:
        for tid, outcome in rows:
            await conn.execute(
                sa_text(
                    "INSERT INTO skill_trials (trial_id, capability_id, outcome, note,"
                    " created_at) VALUES (:t, :c, :o, '', :ts)"
                ),
                {"t": tid, "c": cid, "o": outcome, "ts": same_instant},
            )

    # Guard the premise: if the timestamps were distinct the tiebreak would never
    # run and this test would pass for the wrong reason.
    async with engine.connect() as conn:
        distinct = (
            await conn.execute(
                sa_text(
                    "SELECT COUNT(DISTINCT created_at) FROM skill_trials"
                    " WHERE capability_id = :c"
                ),
                {"c": cid},
            )
        ).scalar_one()
    assert distinct == 1, "the rows must share one timestamp for this to test the tiebreak"

    assert await ledger.consecutive_failures(cid) == 1, (
        "a success between two failures must break the run. Ordering tied rows by"
        " a random trial_id hides the success and counts 2, which suspends a skill"
        " one failure too early"
    )


async def test_consecutive_failures_suspend_an_enabled_capability(
    engine: AsyncEngine,
) -> None:
    """The threshold, the gate it closes, and that it does not fire early."""
    from sora.capability.skills import FAILURE_STREAK_LIMIT, SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    reg = await ledger.upsert_skill_capability(skill_id="tea")
    cid = reg["capability_id"]
    await ledger.set_skill_enabled("tea", enabled=True)
    for _ in range(2):
        await ledger.record_activity_outcome(
            capability_id=cid, activity_outcome="artifact_created"
        )
    assert await ledger.claim_can_do(cid) is True

    # Below the limit the skill stays enabled: one failure is what trying
    # something new usually looks like, and revoking on it would punish newness.
    for i in range(1, FAILURE_STREAK_LIMIT):
        out = await ledger.record_trial(capability_id=cid, outcome="fail")
        assert out["consecutive_failures"] == i
        assert out["suspended"] is False, f"suspended too early at {i}"
        assert await ledger.capability_enabled("skill:tea") is True

    out = await ledger.record_trial(capability_id=cid, outcome="fail")
    assert out["consecutive_failures"] == FAILURE_STREAK_LIMIT
    assert out["suspended"] is True, "the limit must revoke"
    assert await ledger.claim_can_do(cid) is False
    # `capability_enabled` is the tool-visibility gate, so this is what makes a
    # capability-bound tool actually disappear from the model's schema.
    assert await ledger.capability_enabled("skill:tea") is False


async def test_a_partial_breaks_the_streak_and_a_success_does_not_unsuspend(
    engine: AsyncEngine,
) -> None:
    """Two halves of the same rule, both needed.

    `partial` must reset the count -- otherwise starting to make progress still
    ends in revocation. And a later success must NOT silently re-enable:
    recovery is the user's call plus fresh evidence, not something a success
    quietly reverses.
    """
    from sora.capability.skills import FAILURE_STREAK_LIMIT, SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    reg = await ledger.upsert_skill_capability(skill_id="coffee")
    cid = reg["capability_id"]
    await ledger.set_skill_enabled("coffee", enabled=True)

    for _ in range(FAILURE_STREAK_LIMIT - 1):
        await ledger.record_trial(capability_id=cid, outcome="fail")
    assert await ledger.consecutive_failures(cid) == FAILURE_STREAK_LIMIT - 1

    partial = await ledger.record_trial(capability_id=cid, outcome="partial")
    assert partial["consecutive_failures"] == 0, "a partial must break the run"
    assert partial["suspended"] is False
    assert await ledger.consecutive_failures(cid) == 0
    # The count restarts rather than resuming near the limit.
    after = await ledger.record_trial(capability_id=cid, outcome="fail")
    assert after["consecutive_failures"] == 1

    for _ in range(FAILURE_STREAK_LIMIT - 1):
        await ledger.record_trial(capability_id=cid, outcome="fail")
    assert await ledger.capability_enabled("skill:coffee") is False

    # A success afterwards does not re-enable it.
    ok = await ledger.record_trial(capability_id=cid, outcome="success")
    assert ok["suspended"] is False and ok["consecutive_failures"] == 0
    assert await ledger.capability_enabled("skill:coffee") is False, "a success must not unsuspend"
    assert await ledger.claim_can_do(cid) is False

    # Only the user turns it back on.
    await ledger.set_skill_enabled("coffee", enabled=True)
    assert await ledger.capability_enabled("skill:coffee") is True


async def test_every_trial_outcome_returns_the_same_reading_shape(
    engine: AsyncEngine,
) -> None:
    """A caller must not need to know which outcomes carry which keys.

    Regression: `suspended`/`consecutive_failures` were added only on the
    failure path, so `reading["suspended"]` raised KeyError on a partial --
    the caller discovers the contract was never a contract.
    """
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    reg = await ledger.upsert_skill_capability(skill_id="notes")
    cid = reg["capability_id"]
    await ledger.set_skill_enabled("notes", enabled=True)

    keysets = []
    for outcome in ("success", "fail", "partial"):
        out = await ledger.record_trial(capability_id=cid, outcome=outcome)
        keysets.append(set(out))
        # The reported streak must always equal the stored one, whatever the
        # outcome: a reading that disagreed with the table would be worse than
        # no reading.
        assert out["consecutive_failures"] == await ledger.consecutive_failures(cid)
    assert len(set(map(frozenset, keysets))) == 1, f"shapes diverged: {keysets}"


async def test_failure_streak_is_per_capability(
    engine: AsyncEngine,
) -> None:
    """One skill's failures must not revoke another's."""
    from sora.capability.skills import FAILURE_STREAK_LIMIT, SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    a = (await ledger.upsert_skill_capability(skill_id="aaa"))["capability_id"]
    b = (await ledger.upsert_skill_capability(skill_id="bbb"))["capability_id"]
    await ledger.set_skill_enabled("aaa", enabled=True)
    await ledger.set_skill_enabled("bbb", enabled=True)

    for _ in range(FAILURE_STREAK_LIMIT):
        await ledger.record_trial(capability_id=a, outcome="fail")

    assert await ledger.capability_enabled("skill:aaa") is False
    assert await ledger.capability_enabled("skill:bbb") is True, "b was dragged down with a"
    assert await ledger.consecutive_failures(b) == 0


# ---------------------------------------------------------------------------
# §10: "技能版本和历史 outcome 保留，不能静默用新步骤覆盖旧能力."
#
# SkillFileStore.write replaces SKILL.md in place, and the ledger's re-save path
# left status and competence untouched, so re-learning the same skill_id with
# different steps carried the old verdict forward: she could claim the new steps
# at 0.95 earned by the old ones.
# ---------------------------------------------------------------------------


async def test_resaving_identical_steps_keeps_the_earned_evidence(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """Idempotence must be real -- otherwise this becomes a false revocation.

    The first version of this fix compared the recorded hash against
    ``parameters_fingerprint`` (read from the wrong column) and so reported
    ``body_changed`` for an identical re-save, wiping competence on every
    write. A skill agent that re-saves on every turn would have been reset
    every turn.
    """
    from sora.capability.skill_files import _skill_write_tool
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    store = SkillFileStore(tmp_path / "skills")
    runtime = {"skill_store": store, "skills": ledger, "data_dir": tmp_path}
    args = {"skill_id": "tea", "name": "泡茶", "content": "步骤A"}

    first = await _skill_write_tool(dict(args), **runtime)
    cid = first["capability"]["capability_id"]
    await ledger.set_skill_enabled("tea", enabled=True)
    for _ in range(3):
        await ledger.record_activity_outcome(capability_id=cid, activity_outcome="artifact_created")
    conf = await ledger.competence(cid)
    assert conf is not None and conf >= 0.6 and await ledger.claim_can_do(cid) is True

    # Byte-for-byte the same steps.
    again = await _skill_write_tool(dict(args), **runtime)
    assert again["capability"]["body_changed"] is False
    assert again.get("evidence_withdrawn") is not True
    assert await ledger.competence(cid) == conf, "an identical re-save wiped competence"
    assert await ledger.claim_can_do(cid) is True
    assert await ledger.capability_enabled("skill:tea") is True

    # Whitespace at the edges is normalised by write(), so it is not a change.
    padded = await _skill_write_tool(
        {"skill_id": "tea", "name": "泡茶", "content": "  步骤A  "}, **runtime
    )
    assert padded["capability"]["body_changed"] is False
    assert await ledger.competence(cid) == conf


async def test_resaving_different_steps_withdraws_the_old_evidence(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """Different steps must not inherit a verdict earned by the old ones.

    ``None`` confidence (not ``0.0``) is the point: it says "never measured
    against these steps", which is a different fact from "measured and found
    wanting", and only the former justifies letting her re-earn it from the
    usual 0.5 prior instead of a decayed score.
    """
    from sora.capability.skill_files import _skill_write_tool
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    store = SkillFileStore(tmp_path / "skills")
    runtime = {"skill_store": store, "skills": ledger, "data_dir": tmp_path}

    first = await _skill_write_tool(
        {"skill_id": "tea", "name": "泡茶", "content": "步骤A"}, **runtime
    )
    cid = first["capability"]["capability_id"]
    await ledger.set_skill_enabled("tea", enabled=True)
    for _ in range(3):
        await ledger.record_activity_outcome(capability_id=cid, activity_outcome="artifact_created")
    assert await ledger.claim_can_do(cid) is True

    changed = await _skill_write_tool(
        {"skill_id": "tea", "name": "泡茶", "content": "步骤B：完全不同的做法"}, **runtime
    )
    assert changed["capability"]["body_changed"] is True
    assert changed["capability"]["evidence_withdrawn"] is True
    # Reported on the tool result too: a withdrawal the caller cannot see is
    # how a skill loses competence with no explanation.
    assert changed.get("evidence_withdrawn") is True

    assert await ledger.claim_can_do(cid) is False
    assert await ledger.capability_enabled("skill:tea") is False, "must not stay claimable"
    assert await ledger.competence(cid) is None, "old evidence must not carry over"
    assert await ledger.consecutive_failures(cid) == 0, "old trials must not carry over"

    # Withdrawn, not deleted: the row and the body both survive.
    assert await ledger.capability_for_skill("tea") is not None
    assert await store.read("tea") is not None

    # And it can be re-earned from scratch: the fresh 0.5 prior plus one success
    # is 0.65, which clears the 0.6 threshold -- so re-earning needs one trial,
    # not a replay of the old history. (Asserting "two" here would have encoded
    # arithmetic that is simply wrong.)
    await ledger.set_skill_enabled("tea", enabled=True)
    one = await ledger.record_activity_outcome(
        capability_id=cid, activity_outcome="artifact_created"
    )
    assert one["confidence"] > 0.5, "must start from the prior, not from a decayed score"
    assert await ledger.claim_can_do(cid) is True, "re-earning must be possible"


async def test_a_caller_that_cannot_report_the_body_does_not_trigger_withdrawal(
    engine: AsyncEngine,
) -> None:
    """Omitting the fingerprint means "cannot tell", not "it changed".

    This is the same reading 0051/0052 give a NULL: unknown is not drift. Every
    call site that predates this column must keep working without spurious
    revocations.
    """
    from sora.capability.skills import SkillGrowthStore

    ledger = SkillGrowthStore(engine)
    reg = await ledger.upsert_skill_capability(skill_id="tea", body_fingerprint="hash-a")
    cid = reg["capability_id"]
    await ledger.set_skill_enabled("tea", enabled=True)
    for _ in range(3):
        await ledger.record_activity_outcome(capability_id=cid, activity_outcome="artifact_created")
    conf = await ledger.competence(cid)

    # No fingerprint supplied: must not withdraw.
    again = await ledger.upsert_skill_capability(skill_id="tea")
    assert again["body_changed"] is False and again["evidence_withdrawn"] is False
    assert await ledger.competence(cid) == conf

    # A first-time fingerprint stated for the same body recorded as NULL is also
    # not a change (nothing to compare against).
    fresh = await ledger.upsert_skill_capability(skill_id="coffee")
    recorded = await ledger.upsert_skill_capability(skill_id="coffee", body_fingerprint="hash-x")
    assert recorded["evidence_withdrawn"] is False
    assert fresh["evidence_withdrawn"] is False
