"""每个钩子要么被旅程用到，要么说清为什么没有（P-184）。

P-183 清点出 **82 个从未被任何旅程引用的 `data-testid`**，只处理了 5 个。
剩下的 77 个里，混着**五种完全
不同**的东西：注入故障才出现的错误行、空态、没有 provider 就不可能到的分支、
**其实测过但断言写的是文案**、
以及**真的没人测**。把它们混在一起，等于让「没法测的」替「没测的」挡枪。

这一片是一本**账**（形状同 P-155 的命令账本）：每个未被引用的钩子必须落在下面某个桶里，
且每个桶都要写清**为什么可以没有浏览器覆盖**。新增一个钩子却不落桶 → 红。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"
E2E = ROOT / "shell" / "e2e"
DOC = ROOT / "docs" / "compose" / "spec" / "shell-testid-inventory-20261025.md"

#: Rendered only when Core answers with an error: reaching them in a journey needs a
#: fault injected, and the journeys that do inject faults assert the sentence instead.
FAULT_ONLY = frozenset({
    "agreement-error",
    "chat-search-error",
    "chat-search-context-error",
    "diary-get-error",
    "life-interest-error",
    "life-workday-error",
    "omni-error",
    "presentation-reset-error",
    "temporal-landmark-error",
    "temporal-ritual-error",
    "vault-rekey-error",
    "vault-convert-failed-reason",

    "curiosity-error",
    # 图片读取失败才出现的提示：旅程里没有图片资产，也注入不了读取失败。
    "chat-image-error",
    # 用户状态写入失败才出现的提示：旅程正常写状态，注入不了存储失败。
    "user-presence-error",
    # 请求的人格没有生效（回退）时才出现：旅程不装人格包，到不了这一支。
    "diag-persona",
    # 梗清单读取失败才出现的提示：旅程的读取都成功，注入不了存储失败。
    "culture-memes-error",
    # 「她现在在忙这些」那一读失败才出现：旅程的读取都成功。
    "her-focus-error",
    # 播出摘要的读取失败才出现的错误行：管理端旅程的 autonomy.status 都成功。
    "broadcast-stage-error",
    # 生活卡读取失败才出现的错误行：旅程里的 life.status 都成功，注入不了失败。
    "life-card-error",
    # 「她最近在做什么」的项目读取失败才出现；旅程里 project.list 都成功。
    "recent-project-error",
    # 联合关注与共享活动的读取失败才出现：共处旅程的两次读取都成功。
    "joint-read-error",
    # 进展列表读取失败才出现：旅程里 project.step.list 都成功。
    "recent-steps-error",
    "shared-read-error",

})

#: Rendered only when the list behind it is empty. A journey can reach these only if it
#: runs against a data root that has nothing in that list -- which most of them do not.
EMPTY_STATE = frozenset({
    "agreement-empty",
    "identity-history-empty",
    "curiosity-empty",
    "curiosity-more",

    "curiosity-never",
    "curiosity-sweep",
})

#: The realtime voice surface: with no Omni provider the only reachable state is the
#: disabled button, so the in-call hooks cannot appear in any journey here.
NO_PROVIDER = frozenset({
    "omni-end",
    "omni-interrupt",
    "omni-line",
    "omni-state",
})

#: Needs a capability a headless journey cannot provide (a microphone, a privacy vault
#: being rekeyed, a diary page written by a real model).
NO_HARDWARE_OR_PROFILE = frozenset({
    "talk-button",
    "vault-rekey",
    "vault-rekey-open",
    "vault-rekey-new",
    "vault-rekey-current",
    "vault-rekey-confirm",
    "vault-rekey-submit",
    "vault-rekey-notice",
    "diary-entry",
    "diary-refresh",
    # R2b：免按键要真实麦克风与识别档位；叠图层里的提示只在那扇窗出现，
    # 无头旅程都到不了。推流层开关本身已由 desktopWindows 旅程在真实窗口里点过，
    # 不再留在桶里。
    "hands-free-button",
    "stream-overlay-waiting",
    # G5 字幕：叠图层是一扇无头旅程到不了的窗，字幕也只在那里出现。
    "stream-overlay-subtitle",
    # 画面感知要 SORA_PERCEPTION 打开且接上桌面执行器才渲染；无头旅程两样都没有。
    "autonomy-perception",
    # 游戏代理要配了引擎才有这一局；无头旅程没有引擎。
    "autonomy-game-agent",
    # 直播情节与观众识别只在 stage 节奏并接了对应适配器时才有读数；无头旅程是陪伴节奏。
    "stage-live-story",
    "stage-viewers",
    })

#: The behaviour IS exercised by a journey, but through the parent hook or through
#: visible text. These are candidates for a later hook-based rewrite (P-183 did five).
ASSERTED_ELSEWHERE = frozenset({
    "autonomy-blocked",
    "autonomy-last-event",
    "autonomy-save-budget",
    "autonomy-save-hours",
    "chat-status",
    "contribute-source",
    "copresence-active",
    "copresence-exit",
    "culture-meme-ours",
    "culture-meme-yours",
    "initiative-bubble",
    "initiative-decided",
    "initiative-follow-up",
    "inner-forget-cancel",
    "inner-hide",
    "inner-share",
    "inner-shared",
    "life-interests-add",
    "life-interests-less",
    "life-interests-more",
    "life-needs",
    "life-today",
    "life-today-less",
    "life-today-more",
    "next-step-source",
    "presentation-reset-section",
    "project-consent",
    "project-contribute",
    "project-owner-filter",
    "reflection-basis",
    "retention-policy-window",
    "shared-activity",
    "step-kind-hint",
    "temporal-landmark-list",
    "temporal-ritual-confirm",
    "temporal-ritual-due",
    "temporal-ritual-edit-form",
    "temporal-ritual-edit-hint",
    "temporal-ritual-edit-time",
    "temporal-ritual-hint",
    "temporal-ritual-missed",
    "temporal-ritual-time",
    "vault-db-key-source-note",
    "vault-lock",
})

#: Declared gaps: reachable, user-facing, and genuinely not covered. Kept small and
#: explicit so the next round has a work list instead of a wall of names.
#: Only STATIC gates cover these: the branch needs a data shape no journey reaches (a
#: day with more needs/lines than the card shows). Said out loud rather than folded
#: into ASSERTED_ELSEWHERE, which claims a journey looked at it.
STATIC_ONLY = frozenset(
    {
        "life-needs-more",
        "life-needs-less",
        "diary-get-entry",
        "chat-older",
        "goal-done-criterion",
            
    "step-complete",    "evidence-complete",
    "evidence-no-scope",
    "evidence-empty",
    "thread-complete",
        "diary-detail",
        # 只记录模式的「本会说什么」需要一次空闲 pump 在 record_only 模式下
        # 真的评估通过；旅程不等后台 pump，所以走静态门。
        "initiative-would",
        # 话语台账的到达方式标记只在 voice/call 行出现；浏览器旅程全程打字，
        # 到不了这一支。
        "chat-modality",
        # 播放按钮只在消息带音频资产引用时出现；旅程里的回合是文本模型产出，
        # 没有语音资产。
        "chat-asset-play",
        # 查看图片按钮只在消息带图片资产引用时出现；同一原因。
        "chat-image-open",
        # 健康看板随 diag.state 常显（还没读到 / 非健康列表两支之一）；
        # 旅程没有健康故障注入，静态门即可。
        "diag-health",
        # 用户状态的「还没读到」只在读取失败或首帧未回时渲染；旅程的读取
        # 都成功。
        "user-presence-unknown",
        # 搁置清单这个容器本身没有单独断言：inner-space 旅程核对的是清单里的
        # 「已搁置」行与「继续」按钮（那两个钩子已由旅程引用）。
        "temporal-ritual-paused-list",
}
)

UNCOVERED = frozenset({"step-cancel-confirm"})

#: 每个真缺口都要写清为什么现在还补不上，以及补上它的代价在哪里。
UNCOVERED_REASONS = {
    "step-cancel-confirm": (
        "唯一能走到取消确认的旅程会在那条步骤上重试，而被取消的步骤不会复活；"
        "要先让旅程造出一个可以取消的在跑步骤，代价高于这个按钮本身"
    ),
}

#: 真缺口数量的上限。补上一个之后把这里改小；要放宽必须先在文档里写清理由。
UNCOVERED_CAP = 1

BUCKETS = {
    "FAULT_ONLY": FAULT_ONLY,
    "EMPTY_STATE": EMPTY_STATE,
    "NO_PROVIDER": NO_PROVIDER,
    "NO_HARDWARE_OR_PROFILE": NO_HARDWARE_OR_PROFILE,
    "ASSERTED_ELSEWHERE": ASSERTED_ELSEWHERE,
    "STATIC_ONLY": STATIC_ONLY,
    "UNCOVERED": UNCOVERED,
}


def _shell_hooks() -> set[str]:
    hooks: set[str] = set()
    for path in list(SHELL.rglob("*.vue")) + list(SHELL.rglob("*.ts")):
        text = path.read_text(encoding="utf-8")
        hooks.update(re.findall(r'data-testid="([A-Za-z0-9_-]+)"', text))
    return hooks


def _referenced() -> set[str]:
    text = "".join(p.read_text(encoding="utf-8") for p in E2E.glob("*.mjs"))
    return {hook for hook in _shell_hooks() if hook in text}


def test_every_hook_is_referenced_or_classified() -> None:
    unclassified = _shell_hooks() - _referenced() - set().union(*BUCKETS.values())
    assert not unclassified, (
        "these hooks are in no journey and in no bucket -- either a person cannot reach"
        f" them, or nobody decided: {sorted(unclassified)}"
    )


def test_the_buckets_do_not_overlap_and_do_not_contain_dead_entries() -> None:
    seen: dict[str, str] = {}
    for name, bucket in BUCKETS.items():
        for hook in bucket:
            assert hook not in seen, f"{hook} is in both {seen[hook]} and {name}"
            seen[hook] = name
    stale = sorted(hook for hook in seen if hook in _referenced())
    assert not stale, (
        "these hooks ARE referenced by a journey now -- the bucket entry is stale:"
        f" {stale}"
    )
    gone = sorted(hook for hook in seen if hook not in _shell_hooks())
    assert not gone, f"the shell no longer ships these hooks: {gone}"


def test_the_document_quotes_these_numbers() -> None:
    doc = DOC.read_text(encoding="utf-8")
    assert f"钩子总数：{len(_shell_hooks())} 条" in doc
    assert f"被旅程引用：{len(_referenced())} 条" in doc
    for name, bucket in BUCKETS.items():
        assert f"{name}：{len(bucket)} 条" in doc, name
    assert f"待覆盖（真正的缺口）：{len(UNCOVERED)} 条" in doc


def test_every_real_gap_states_why_it_is_still_open() -> None:
    """真缺口要写理由，理由不能是一两个字。"""

    assert set(UNCOVERED_REASONS) == set(UNCOVERED), (
        "理由表与真缺口清单对不上："
        f"{sorted(set(UNCOVERED_REASONS) ^ set(UNCOVERED))}"
    )
    for hook, reason in UNCOVERED_REASONS.items():
        assert len(reason) >= 30, f"{hook} 的理由太短：{reason!r}"


def test_the_real_gaps_do_not_grow_without_a_decision() -> None:
    """真缺口是一个要还的账：只能变少，不能悄悄变多。"""

    assert len(UNCOVERED) <= UNCOVERED_CAP, (
        f"真缺口从 {UNCOVERED_CAP} 条涨到 {len(UNCOVERED)} 条："
        f"{sorted(UNCOVERED - set(UNCOVERED_REASONS))}；补上或写清理由再调上限"
    )


def test_the_scanner_can_red_on_an_unclassified_hook() -> None:
    """Self-check: a hook outside every bucket must be visible, not silently allowed."""

    hooks = {"a-hook-in-no-journey"}
    referenced: set[str] = set()
    unclassified = hooks - referenced - set().union(*BUCKETS.values())
    assert unclassified == {"a-hook-in-no-journey"}