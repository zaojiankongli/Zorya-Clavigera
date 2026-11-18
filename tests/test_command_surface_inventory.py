"""每条 IPC 命令的归宿：有界面 / 故意没有界面 / 等设计（P-155 建账，P-159 增「等设计」）。

「能力在，入口不在」这条线一连做了九片，每一片都是**先发现、再补**。可是**发现**一直靠人肉扫描：
登记命令 168 条，壳里引用 122 条，剩下 46 条**没人知道**是「故意没界面」还是「忘了做」。

这一片把这张表**钉进测试**：每条命令要么在壳里出现，要么落在下面几个桶里，**一条都不许悬空**：

- NO_UI_MAINTENANCE：运维 / CLI / 索引 / 迁移 / 诊断，本来就不该有界面；
- NO_UI_BY_PUSH：读的东西随 core.snapshot 推给壳，单独一条读命令对界面是多余的；
- NO_UI_MODEL_FACING：模型或运行时自己发起的写，人没有理由直接点；
- NO_UI_BY_CONVERSATION：通过对话声明的东西，Core 从聊天里读；
- BLOCKED_ON_DESIGN：能力在，但契约没定，先别接界面（P-159 写了契约，测试要求文档点名它们）；
- USER_FACING_GAP：用户能力、今天点不到、**也没在设计里**——每条要写清缺什么。

这个门**不去核实理由的文字**（那是人的判断），它核实的是「**一条都不许没归处**」、
「归了类的仍然确实没接线」（否则声明过期）、「等设计的必须有设计文档点名」。
"""

from __future__ import annotations

from pathlib import Path

from sora.ipc.server import _REGISTERED_HANDLERS

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"
DOC = ROOT / "docs" / "compose" / "spec" / "command-surface-inventory-20261024.md"
DESIGN_DOC = ROOT / "docs" / "compose" / "spec" / "voice-omni-design-20261024.md"

#: 运维 / CLI / 索引 / 迁移 / 诊断：不该有界面。
# P-293 MOVED ONE ENTRY OUT OF THIS BUCKET: `backup.inspect` used to sit here as
# "maintenance, no UI needed". That classification was wrong, and the shell proves it:
# a user can create a backup and VERIFY ITS HASH but had no way to see what was inside
# -- "is it intact" and "what would I get back" are different questions, and only the
# first was answerable. It is now rendered by SettingsPanel.vue (data-testid
# backup-inspect), so listing it as no-UI would be a stale entry and this test says so.
#
# The lesson is about the bucket itself, not the one entry: "maintenance" was used to
# mean "nobody needs to click this", but `backup.inspect` is a READ ABOUT THE USER'S OWN
# DATA. That is the same shape as backup.verify, which always had a button.
NO_UI_MAINTENANCE: frozenset[str] = frozenset(
    {
        "activity.outcome.get",
        "agenda.sweep",
        "autonomy.reconcile",
        "capabilities.list",
        "fork.detect",
        "index.drain",
        "index.rebuild",
        "index.stats",
        "lineage.retire",
        "memory.insights",
        "memory.provider_status",
        "memory.suppressions",
        "migration.verify",
        "retention.apply",
        "sim.list",
        "sim.plan",
    }
)

#: 随 core.snapshot 推给壳：单独一条读命令对界面是多余的。
NO_UI_BY_PUSH: frozenset[str] = frozenset(
    {
        "attention.get",
        "care.pref.list",
        "care.resource.list",
        "energy.get",
        "identity.get",
        "identity.snapshot",
        "metacog.claims",
        "mood.get",
        "needs.get",
        "presentation.set",
        "project.question.status",
        "project.step.get",
        "reflection.list",
    }
)

#: 模型 / 运行时自己发起的写：人没有理由直接点。
NO_UI_MODEL_FACING: frozenset[str] = frozenset(
    {
        "agenda.view",
        "entity.resolve",
        # P-319: this was never classified at all -- it only looked like it had a
        # surface because a COMMENT in GoalCard.vue spelled the command name, and
        # the old scan was a raw text search. The shell has never sent it.
        # It belongs here: a proposal enters at CANDIDATE and the person accepts it
        # with goal.accept (or makes their own with goal.create), while the runtime
        # originates proposals through life.propose_goal. Nobody clicks propose.
        "goal.propose",
        "goal.advance",
        "identity.drift",
        "life.interest.touch",
        "memory.import",
        "project.append",
        "reflection.induct",
        "tool.manifest",
        "tool.propose",
        "tool.save_note",
        "voice.profiles",
    }
)

#: 通过**对话**声明的东西：Core 从聊天里读，没有按钮也不需要按钮。
NO_UI_BY_CONVERSATION: frozenset[str] = frozenset({"culture.meme.add"})

#: 用户能力、今天点不到、也没在设计里：每条要说清缺什么。
USER_FACING_GAP: dict[str, str] = {}

#: 没有入口的能力本来是一条要还的账。账已经还清，所以上限是零：
#: 要记一条新的，必须先在文档里写清为什么今天接不上，再把这个数改大。
USER_FACING_GAP_CAP = 0


def _referenced() -> set[str]:
    """Commands the shell actually names, in CODE -- not in prose.

    P-319: this used to search the raw text, so a command name mentioned in a
    comment counted as "the shell has a surface for it". Adding a comment that
    explained `presentation.set` was enough to make this gate declare the -
    NO_UI_BY_PUSH entry stale, even though the shell has never sent that command.
    Measuring "does the shell name this key" means looking where names live:
    string literals. Everything the shell sends or compares against is a literal
    (send("x"), request("x"), reply.type === "x"), so literals are the surface.
    """
    import re

    literal = re.compile(r"[\"'`]([^\"'`\n]*)[\"'`]")
    names: set[str] = set()
    sources = [
        p.read_text(encoding="utf-8")
        for p in list(SHELL.rglob("*.ts")) + list(SHELL.rglob("*.vue"))
    ]
    for source in sources:
        for literal_text in literal.findall(source):
            for name in _REGISTERED_HANDLERS:
                if name in literal_text:
                    names.add(name)
    return names

def test_every_command_is_either_reachable_or_classified() -> None:
    referenced = _referenced()
    classified = (
        NO_UI_MAINTENANCE
        | NO_UI_BY_PUSH
        | NO_UI_MODEL_FACING
        | NO_UI_BY_CONVERSATION
        | set(USER_FACING_GAP)
    )
    registered = set(_REGISTERED_HANDLERS)

    unknown = classified - registered
    assert not unknown, f"classified commands Core no longer registers: {sorted(unknown)}"

    both = referenced & classified
    assert not both, (
        "these have a surface AND are classified as no-UI/gap -- the entry is stale:"
        f" {sorted(both)}"
    )

    orphans = registered - referenced - classified
    assert not orphans, (
        "every command needs a disposition (a surface or a no-UI bucket):"
        f" {sorted(orphans)}"
    )


def test_the_voice_design_survives_its_own_bucket() -> None:
    """The four voice commands now have a surface, so the blocked bucket is gone.

    The design document stays: it still carries the contract, the two open product
    questions and the acceptance list. What must NOT happen is the document quietly
    losing the sentence that says it is not an acceptance pass.
    """

    assert DESIGN_DOC.exists(), f"the design document is gone: {DESIGN_DOC}"
    design = DESIGN_DOC.read_text(encoding="utf-8")
    assert "**不是**验收通过" in design
    for name, note in USER_FACING_GAP.items():
        assert note.strip(), f"{name} is a gap with no note"
        assert len(note) >= 30, f"{name} 的说明太短：{note!r}"


def test_the_gaps_do_not_grow_without_a_decision() -> None:
    """没有入口的能力只能变少：记账已经还清，涨一条要先说明理由。"""

    assert len(USER_FACING_GAP) <= USER_FACING_GAP_CAP, (
        f"没有入口的能力从 {USER_FACING_GAP_CAP} 条涨到 {len(USER_FACING_GAP)} 条："
        f"{sorted(USER_FACING_GAP)}；补上入口或把上限与文档一起改"
    )


def test_the_document_quotes_these_numbers() -> None:
    doc = DOC.read_text(encoding="utf-8")
    assert f"登记命令 {len(_REGISTERED_HANDLERS)} 条" in doc
    assert f"没有入口的能力：{len(USER_FACING_GAP)} 条" in doc
    no_ui = (
        len(NO_UI_MAINTENANCE)
        + len(NO_UI_BY_PUSH)
        + len(NO_UI_MODEL_FACING)
        + len(NO_UI_BY_CONVERSATION)
    )
    assert f"故意没有界面：{no_ui} 条" in doc