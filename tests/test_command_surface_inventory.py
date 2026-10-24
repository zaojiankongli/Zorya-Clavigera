"""每条 IPC 命令的归宿：有界面 / 故意没有界面 / 还没有入口（P-155）。

「能力在，入口不在」这条线一连做了九片 ✓（P-142 / P-146 / P-147 / P-148 / P-149 / P-150 /
P-152 / P-153 / P-154 ✓），每一片都是**先发现、再补** ✓。可是**发现**一直靠人肉扫描 ✗：
登记命令 168 条 ✓，壳里引用 121 条 ✓，剩下 47 条**没人知道**是「故意没界面」还是「忘了做」✗。

这一片把这张表**钉进测试** ✓：每条命令要么在壳里出现 ✓，要么落在下面三个桶里 ✓，
**一条都不许悬空** ✓。三个桶：

- `NO_UI_MAINTENANCE` ✓：运维 / CLI / 索引 / 迁移 / 诊断类 ✓，本来就不该有界面 ✓；
- `NO_UI_BY_PUSH` ✓：读的东西随 `core.snapshot` 推给壳 ✓，单独一条读命令对界面是多余的 ✓；
- `NO_UI_MODEL_FACING` ✓：模型或运行时自己发起的写 ✓，人没有理由直接点 ✓；
- `USER_FACING_GAP` ✓：**用户能力，但今天点不到** ✓——每条必须写清缺什么 ✓。

这个门**不去核实理由的文字** ✗（那是人的判断 ✓）——它核实的是「**一条都不许没归处**」✓、
「归了类的仍然确实没接线」✓（否则声明过期 ✓）、「新增的界面把条目从 gap 里挪走」✓。
"""

from __future__ import annotations

from pathlib import Path

from sora.ipc.server import _REGISTERED_HANDLERS

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"
DOC = ROOT / "docs" / "compose" / "spec" / "command-surface-inventory-20261024.md"

#: 运维 / CLI / 索引 / 迁移 / 诊断：不该有界面。
NO_UI_MAINTENANCE: frozenset[str] = frozenset(
    {
        "agenda.sweep",
        "activity.outcome.get",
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
#: life.interest.add 离开这个桶（P-156 补了生活卡入口），culture.meme.add 进来
#: （「记住这个梗：……」是它的入口，卡片只负责列出来）。
NO_UI_BY_CONVERSATION: frozenset[str] = frozenset({"culture.meme.add"})

#: 用户能力，但今天点不到：每条要说清缺什么、该放在哪。
USER_FACING_GAP: dict[str, str] = {
    "voice.omni.start": (
        "实时语音会话没有入口：provider 配置在，会话本身点不到。"
        "需要完整设计（麦克风授权、打断、字幕），不是一轮的接线。"
    ),
    "voice.omni.close": "同上：会话能开才谈得上关。",
    "voice.omni.interrupt": "同上：打断是会话的一部分。",
    "voice.omni.send_audio": "同上：音频上行没有任何界面。",
}


def _shell_source() -> dict[str, str]:
    out: dict[str, str] = {}
    for path in list(SHELL.rglob("*.ts")) + list(SHELL.rglob("*.vue")):
        out[str(path)] = path.read_text(encoding="utf-8")
    return out


def _referenced() -> set[str]:
    sources = _shell_source()
    return {name for name in _REGISTERED_HANDLERS if any(name in s for s in sources.values())}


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
        "every command needs a disposition (a surface, or one of the three no-UI"
        f" buckets, or USER_FACING_GAP): {sorted(orphans)}"
    )


def test_the_gap_list_says_what_is_missing() -> None:
    assert USER_FACING_GAP, "the gap list is empty -- fold it away"
    for name, note in USER_FACING_GAP.items():
        assert note.strip(), f"{name} is a gap with no note"
    # The four voice commands are one design, so the list must not drift apart.
    voice = {name for name in USER_FACING_GAP if name.startswith("voice.")}
    assert voice == {
        "voice.omni.start",
        "voice.omni.close",
        "voice.omni.interrupt",
        "voice.omni.send_audio",
    }, voice


def test_the_document_quotes_these_numbers() -> None:
    doc = DOC.read_text(encoding="utf-8")
    assert f"登记命令 {len(_REGISTERED_HANDLERS)} 条" in doc, (
        "the inventory must quote the live command count"
    )
    assert f"没有入口的能力：{len(USER_FACING_GAP)} 条" in doc
    no_ui = (
        len(NO_UI_MAINTENANCE)
        + len(NO_UI_BY_PUSH)
        + len(NO_UI_MODEL_FACING)
        + len(NO_UI_BY_CONVERSATION)
    )
    assert f"故意没有界面：{no_ui} 条" in doc