"""梗要真的进到对话里——两边都用过才算「我们的」（P-66）。

shared-culture §2：共同文化里有「梗和暗号」；§4：「共同文化必须来自双方实际使用或确认。
**早空单方面觉得好笑不代表是共同梗**」。

P-65 补了**看得见**那一半；这一片补**用得上**那一半：

- 提示里**带着你们的梗** ✓（她才可能用得上 ✓）；
- 她用了 → 那一条**用过次数 +1** ✓，并且从「你记下的」变成「**我们的**」✓——她的使用是
  **第二边** ✓（你的那一边是你自己声明它 ✓）。

**判据是字面的**：那句话必须出现在消息里 ✓。模型改写了就**不算用过** ✓——「差不多用过」
不是「用过」 ✓。

本文件钉住：

- 她用了 → 次数 +1 ✓，状态变成 shared ✓；
- 你自己声明它 → 你的那一次也算用 ✓（但**不**因此变成「我们的」✓）；
- 提示里**带着**那些梗 ✓（安静的日子不添一行 ✓）；
- 提示的装配登记了这一步 ✓（没有登记 → 装配期就会拒绝 ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.inner.culture import SharedCultureStore
from sora.runtime import contributors as contrib
from sora.runtime.prompt import PromptAssemblyRegistry, PromptAssemblySpec
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
PROMPT = REPO / "core" / "src" / "sora" / "runtime" / "prompt.py"
RUNS = REPO / "core" / "src" / "sora" / "runtime" / "runs.py"


@pytest_asyncio.fixture
async def culture(tmp_path: Path):
    eng = await create_engine(tmp_path / "culture-use.db")
    await apply_migrations(eng)
    yield SharedCultureStore(eng)
    await dispose_engine(eng)


async def test_her_use_makes_it_ours(culture: SharedCultureStore) -> None:
    """Her use is the second side; the person's side was the declaration."""
    meme = await culture.remember_meme(text_content="猫猫点头")
    assert meme["item_id"]

    used = await culture.note_use(text_in="她笑了笑，说：猫猫点头", by_her=True)
    assert [item["item_id"] for item in used] == [meme["item_id"]]
    assert used[0]["times_used"] == 1
    assert used[0]["status"] == "shared", (
        "both sides have used it now -- that is what makes it ours (§4)"
    )

    listed = await culture.list_memes()
    assert listed[0]["status"] == "shared"
    assert listed[0]["times_used"] == 1


async def test_your_declaration_is_your_use_but_not_ours(culture: SharedCultureStore) -> None:
    """Declaring it is your side. It is not ours until she uses it too."""
    await culture.remember_meme(text_content="猫猫点头")
    await culture.note_use(text_in="记住这个梗：猫猫点头", by_her=False)
    listed = await culture.list_memes()
    assert listed[0]["times_used"] == 1
    assert listed[0]["status"] == "active", (
        "one side is not ours -- the other side has to use it too (§4)"
    )


async def test_a_rewritten_meme_is_not_used(culture: SharedCultureStore) -> None:
    """"差不多用过" is not "用过"."""
    await culture.remember_meme(text_content="猫猫点头")
    used = await culture.note_use(text_in="她笑了笑，点了点头", by_her=True)
    assert used == [], "the phrase has to appear in the message"


async def test_the_prompt_carries_them(culture: SharedCultureStore) -> None:
    """Without this she can never use one -- and then it is never ours."""
    await culture.remember_meme(text_content="猫猫点头")
    line = await contrib.culture_memes(culture, "今天怎么样")
    assert line is not None
    assert "猫猫点头" in line
    # Quiet: no store, no line (the quiet discipline).
    assert await contrib.culture_memes(None, "今天怎么样") is None


def test_the_prompt_assembly_knows_the_step() -> None:
    """A registered step with no handler fails the assembly -- so it must be there."""
    source = PROMPT.read_text(encoding="utf-8")
    assert '"culture.memes"' in source
    runs = RUNS.read_text(encoding="utf-8")
    assert '"culture.memes": lambda text: _c.culture_memes' in runs
    registry = PromptAssemblyRegistry.from_specs(
        [
            PromptAssemblySpec(
                "culture.memes",
                45,
                kind="culture_meme",
                section="relationship",
                priority=55,
                required=False,
                instruction_class="memory_fact",
                stability="volatile",
            )
        ]
    )
    assert registry.select(["culture.memes"])[0].id == "culture.memes"
