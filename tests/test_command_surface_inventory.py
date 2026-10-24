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
NO_UI_MAINTENANCE: frozenset[str] = frozenset(
    {
        "activity.outcome.get",
        "agenda.sweep",
        "autonomy.reconcile",
        "backup.inspect",
        "capabilities.list",
        "fork.detect",
        "index.drain",
        "index.rebuild",
        "index.stats",
        "lineage.retire",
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
        "emotion.get",
        "energy.get",
        "identity.get",
        "identity.snapshot",
        "memory.working",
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
        "goal.advance",
        "health.get",
        "identity.drift",
        "life.interest.touch",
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

#: 等设计的：能力在，契约没定（P-159）。这一桶的条目必须能在设计文档里被点名。
BLOCKED_ON_DESIGN: frozenset[str] = frozenset(
    {
        "voice.omni.start",
        "voice.omni.close",
        "voice.omni.interrupt",
        "voice.omni.send_audio",
    }
)

#: 用户能力、今天点不到、也没在设计里：每条要说清缺什么。
USER_FACING_GAP: dict[str, str] = {}


def _referenced() -> set[str]:
    sources = [
        p.read_text(encoding="utf-8")
        for p in list(SHELL.rglob("*.ts")) + list(SHELL.rglob("*.vue"))
    ]
    return {name for name in _REGISTERED_HANDLERS if any(name in s for s in sources)}


def test_every_command_is_either_reachable_or_classified() -> None:
    referenced = _referenced()
    classified = (
        NO_UI_MAINTENANCE
        | NO_UI_BY_PUSH
        | NO_UI_MODEL_FACING
        | NO_UI_BY_CONVERSATION
        | BLOCKED_ON_DESIGN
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
        "every command needs a disposition (a surface, a no-UI bucket, or"
        f" BLOCKED_ON_DESIGN): {sorted(orphans)}"
    )


def test_the_blocked_commands_point_at_a_real_design() -> None:
    """A "we will do it later" list rots unless the design is a file we can check."""

    assert BLOCKED_ON_DESIGN, "the blocked list is empty -- fold it away"
    assert DESIGN_DOC.exists(), f"the design document is gone: {DESIGN_DOC}"
    design = DESIGN_DOC.read_text(encoding="utf-8")
    for name in sorted(BLOCKED_ON_DESIGN):
        assert name in design, f"{name} is blocked on a design that never mentions it"
    # The exact sentence, not just the two words: a looser check passed even when the
    # status line was edited away (a negative control caught that).
    assert "**不是**验收通过" in design, (
        "the design must say it is not an acceptance pass"
    )
    for name, note in USER_FACING_GAP.items():
        assert note.strip(), f"{name} is a gap with no note"


def test_the_document_quotes_these_numbers() -> None:
    doc = DOC.read_text(encoding="utf-8")
    assert f"登记命令 {len(_REGISTERED_HANDLERS)} 条" in doc
    assert f"等设计：{len(BLOCKED_ON_DESIGN)} 条" in doc
    assert f"没有入口的能力：{len(USER_FACING_GAP)} 条" in doc
    no_ui = (
        len(NO_UI_MAINTENANCE)
        + len(NO_UI_BY_PUSH)
        + len(NO_UI_MODEL_FACING)
        + len(NO_UI_BY_CONVERSATION)
    )
    assert f"故意没有界面：{no_ui} 条" in doc