"""「她现在在忙这些」：一张卡，她自己的话（P-49）。

她的世界要**从真实的东西里长出来**（规格 §2/§3）：她**自己**的目标、她**自己**项目的
下一步。这两样都是她写下的字 ✓，不是系统替她总结的句子 ✓——所以这张卡只是把散在三个
面板里的事实收到一处 ✓。

本文件钉住：

- 卡上出现的是**她的**目标与**她的**项目的下一步 ✓；
- 每一句都是她的原话（目标标题、步骤文字）✓；
- 她没什么在忙的时候，卡**不出现** ✓（安静是正常态）；
- 换到对话视图时会**重读** ✓（她在别处做完一步，回来看到的不能是过时的）。

No Provider runs here.
"""

from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
SHELL = REPO / "shell" / "src"
CARD = SHELL / "components" / "HerFocusCard.vue"
APP = SHELL / "App.vue"
COMPOSABLE = SHELL / "composables" / "useCompanion.ts"


def _template(path: pathlib.Path) -> str:
    text = path.read_text(encoding="utf-8")
    start = text.find("<template>")
    end = text.find("</template>")
    assert start != -1 and end != -1, f"{path.name} has no template block"
    return text[start:end]


def test_the_card_shows_her_own_words() -> None:
    shown = _template(CARD)
    assert 'data-testid="her-focus"' in shown
    assert "goal.title" in shown, "her goal's own title, not a summary of it"
    assert "step.text" in shown, "her own next step, not a summary of it"


def test_the_card_is_silent_when_she_has_nothing_and_nothing_to_report() -> None:
    shown = _template(CARD)
    assert 'v-if="!empty || error"' in shown


def test_the_questions_reach_the_card() -> None:
    """What she is still wondering about is read back from HER OWN notes.

    The Core reads the lines she wrote in her reading notes (P-50) and the
    card shows them; nothing composes them here.
    """
    shown = _template(CARD)
    assert "还想知道" in shown
    assert "item.question" in shown
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "questions" in composable
    core = REPO / "core" / "src" / "sora" / "application" / "activity.py"
    source = core.read_text(encoding="utf-8")
    assert "我还想知道：" in source, (
        "the questions are read back from the line SHE wrote"
    )


def test_the_reads_are_hers() -> None:
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert 'owner: "companion"' in composable, (
        "only HER goals and HER projects belong on this card"
    )
    assert "refreshHerFocus" in composable


def test_the_app_wires_it() -> None:
    app = APP.read_text(encoding="utf-8")
    assert "HerFocusCard" in app
    assert ':goals="herGoals"' in app
    assert ':next-steps="herNextSteps"' in app
    # Coming back to the conversation re-reads it: what she is busy with may
    # have moved while the user was elsewhere.
    assert "refreshHerFocus" in app

def test_a_failed_focus_read_keeps_the_snapshot_and_says_so() -> None:
    """这一读失败时保留上一份完整的样子，并把失败交给卡片上的错误位。"""

    composable = COMPOSABLE.read_text(encoding="utf-8")
    start = composable.index("async function refreshHerFocus")
    end = composable.index("async function ", start + 1)
    block = composable[start:end]
    assert "herGoals.value = []" not in block, "读失败把她这一页清空了"
    assert "herNextSteps.value = []" not in block, "读失败把下一步清空了"
    assert "她这边这一眼没能读出来" in block, "读失败没有任何提示"
    assert 'data-testid="her-focus-error"' in _template(CARD)
    app = APP.read_text(encoding="utf-8")
    assert ':error="herFocusError"' in app, "卡片没有接收错误的位置"
