"""The shell half of the capability slices: are `skill.*` reachable by a person?

`docs/spec/capability-skill-growth-v1.md` §15 ends with "用户可以查看、禁用和删除
每个技能". Core satisfied that from round 1 onward -- the commands exist, the
HANDLERS table dispatches them, and their payloads are tested. But nothing in
`shell/` ever sent one, so the acceptance line was unreachable from the app: a
capability the user cannot reach is not a delivered capability.

Source-level on purpose, the same way `test_active_run_protocol.py` checks its
shell half -- there is no shell test runner, and the browser journey
(`shell/e2e/_skills-panel.e2e.mjs`) covers behaviour but is not run by pytest.

These are cheap and they are the kind of check that would have caught the whole
gap earlier: the previous rounds recorded "zero shell consumers" in prose only.
"""

from __future__ import annotations

from pathlib import Path

SHELL_SRC = Path(__file__).resolve().parents[1] / "shell" / "src"
COMPANION = SHELL_SRC / "composables" / "useCompanion.ts"
PANEL = SHELL_SRC / "components" / "SkillsPanel.vue"


def _read(path: Path) -> str:
    assert path.is_file(), f"{path} is missing"
    return path.read_text(encoding="utf-8")


def test_shell_sends_every_skill_command() -> None:
    """A command Core implements but the shell never sends is unreachable.

    `skill.list` existed since round 1 and was consumed by nobody; this pins all
    five so the next one cannot quietly join it.
    """
    source = _read(COMPANION)
    for command in (
        "skill.list",
        "skill.enable",
        "skill.disable",
        "skill.delete",
        "skill.explain",
    ):
        assert f'"{command}"' in source, f"the shell never sends {command}"


def test_the_explanation_waits_for_its_own_event() -> None:
    """`skill.explain` answers with `skill.limit`, not `skill.state`.

    Every other skill command replies with a fresh `skill.state`; this one does
    not. Waiting on the wrong event leaves the request unresolved forever, and
    the panel would sit on a button that never produces an answer -- a hang
    rather than an error, which is the failure shape this codebase treats as
    the dangerous one.
    """
    source = _read(COMPANION)
    marker = source.index('"skill.explain"')
    # The awaited event list is part of the same call, so it is nearby.
    nearby = source[marker : marker + 200]
    assert '"skill.limit"' in nearby, (
        "skill.explain must await skill.limit; awaiting skill.state hangs"
    )


def test_the_shell_prints_cores_sentence_instead_of_inventing_one() -> None:
    """The reason a skill is unclaimable is Core's verdict, not the UI's.

    §13's first failure mode is 模型知道 API 就宣称有能力, and the defence is an
    answer the user can check. If the panel derived its own sentence from
    `can_claim`, the two places computing one verdict could disagree -- worse
    than showing nothing. So the panel renders Core's `detail`.
    """
    panel = _read(PANEL)
    assert "detail" in panel, "the panel does not render Core's explanation"
    assert "explain" in panel, "the panel never asks for an explanation"
    # The "why" affordance is only meaningful when she cannot claim it.
    assert "can_claim" in panel


def test_the_skills_panel_is_mounted_and_wired_in_the_admin_app() -> None:
    """技能面板在管理端真实挂载，数据走同一条 bridge，占位不再回来。"""

    admin = _read(SHELL_SRC / "AdminApp.vue")
    assert "import SkillsPanel" in admin, "面板没有在管理端挂载，用户点不到它"
    assert 'data-admin-panel="SkillsPanel"' in admin, "管理端没有技能面板的内容块"
    assert 'pending-panel="SkillsPanel"' not in admin, "待接占位又回来了"
    assert "useAdminSkills" in admin, "面板的数据层没有接上"
    data = _read(SHELL_SRC / "admin" / "useAdminSkills.ts")
    for command in ("skill.list", "skill.enable", "skill.disable", "skill.delete"):
        assert f'"{command}"' in data, f"管理端没有调用 {command}"
    assert '"skill.explain"' in data and '"skill.competence"' in data
    sections = _read(SHELL_SRC / "admin" / "sections.ts")
    assert "autonomy" in sections, "管理端没有承载技能的分区"
    companion = _read(COMPANION)
    for command in ("skill.list", "skill.enable", "skill.disable", "skill.delete"):
        assert f'"{command}"' in companion, f"Core 命令 {command} 的调用者消失了"


def test_the_two_core_gates_stay_two_words_in_the_ui() -> None:
    """`status` and `can_claim` are separate verdicts and must not collapse.

    Core can report a skill as enabled and not claimable -- "she knows the
    procedure but has not shown she can do it". Rendering one on/off switch
    would hide exactly the state these slices exist to make visible.
    """
    panel = _read(PANEL)
    assert "can_claim" in panel, "the panel ignores can_claim"
    assert "confidence" in panel, "the panel ignores confidence"
    # null is "never measured", which is a different fact from 0.
    assert "null" in panel, "the panel does not distinguish null from 0"


def test_the_panel_sends_the_bare_skill_id() -> None:
    """The ledger key is `skill:<id>`; the commands take `<id>`.

    Sending the display form back would miss on every lookup, which is the sort
    of bug that only shows up against real data.
    """
    panel = _read(PANEL)
    assert "skill:" in panel, "the panel does not strip the skill: prefix"
