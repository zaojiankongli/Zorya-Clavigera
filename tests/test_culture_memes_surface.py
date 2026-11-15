"""「记住这个梗」记下来了，却谁也看不见（P-65）。

shared-culture §2：共同文化里有「梗和暗号」；§4：「共同文化必须来自双方实际使用或确认。
**早空单方面觉得好笑不代表是共同梗**」。

Core 那一半**早就在工作**：用户在对话里说「记住这个梗：……」→ Core 把它记下来 ✓
（两个写路径都有 ✓），还有 `culture.meme.list/add` 两个命令 ✓。**缺的是壳那一半**——
壳上一次都没用过它们（又一个 P-19 那个形状 ✓）：那一行被写下、然后**没有任何人读**。

这一片补上：

- 壳：一张「**你记下的梗**」的卡 ✓（列出 ✓，还能「**收起来**」✓）；
- Core：一条 `culture.meme.retire` ✓（存根里本来就有 retire ✓，只是没有命令能到它 ✓）；
- 记下来的是**那句话本身**，不是那句「记住这个梗：」的壳 ✓。

**标签为什么是「你记下的」而不是「我们的」**：共同要**两边都用过**才算成立（§4 ✓），而
**她还没有用过它们**（提示里没有 ✓）——写成「我们的」就是替她认领 ✗。

本文件钉住：

- 抽取的是**短语**（「记住这个梗：猫猫点头」→「猫猫点头」✓）；
- 收起来之后，那一条**不在列表里**了 ✓；
- 卡上写的是「你记下的」✓——**不替她认领** ✓。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.inner.culture import SharedCultureStore
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "CultureMemesCard.vue"
COMPOSABLE = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


@pytest_asyncio.fixture
async def culture(tmp_path: Path):
    eng = await create_engine(tmp_path / "culture.db")
    await apply_migrations(eng)
    yield SharedCultureStore(eng)
    await dispose_engine(eng)


def test_the_meme_keeps_the_phrase_not_the_form_of_words() -> None:
    """The cue is a form of words; the joke is the thing itself."""
    assert SharedCultureStore.meme_cue("记住这个梗：猫猫点头") == "猫猫点头"
    assert SharedCultureStore.meme_cue("我们的梗：猫猫点头") == "猫猫点头"
    assert SharedCultureStore.meme_cue("今天天气不错") is None


async def test_a_taken_back_meme_leaves_the_list(culture: SharedCultureStore) -> None:
    meme = await culture.remember_meme(text_content="猫猫点头")
    assert [item["item_id"] for item in await culture.list_memes()] == [meme["item_id"]]
    assert await culture.retire(meme["item_id"]) is True
    assert await culture.list_memes() == [], (
        "a meme the person took back must not come back on its own"
    )


def test_the_card_does_not_claim_them_as_ours_yet() -> None:
    """§4: it takes BOTH sides to make a meme ours.

    P-65 (the surface) had only "你记下的" -- one group, because nothing had
    ever been used by her side. P-66 added the second half: a meme she has
    used too IS ours, and the card says so. The rule is now sharper, not
    weaker: the OURS group holds the shared ones and NOTHING else.
    """
    card = CARD.read_text(encoding="utf-8")
    assert "你记下的梗" in card, "the ones you declared and she has not used"
    assert "我们的梗" in card, "the ones both of you have used"
    # The split is by Core's own status -- the card does not decide.
    assert 'meme.status === "shared"' in card, (
        "only a meme Core calls shared may be shown as ours"
    )
    assert 'data-testid="culture-meme-ours"' in card
    assert 'data-testid="culture-meme-yours"' in card
    assert 'data-testid="culture-meme-retire"' in card
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "culture.meme.list" in composable
    assert "culture.meme.retire" in composable

def test_a_failed_meme_read_keeps_the_list_and_says_so() -> None:
    """梗清单读失败要保留上一份，并把失败交给卡片上的错误位（`memesError`）。"""

    composable = COMPOSABLE.read_text(encoding="utf-8")
    start = composable.index("async function refreshCultureMemes")
    end = composable.index("async function ", start + 1)
    block = composable[start:end]
    assert "cultureMemes.value = []" not in block, "读失败把梗清单清空了"
    assert "你记下的梗没能读出来" in block, "读失败没有任何提示"
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="culture-memes-error"' in card
    app = (REPO / "shell" / "src" / "App.vue").read_text(encoding="utf-8")
    assert ':error="memesError"' in app, "卡片没有接收错误的位置"
