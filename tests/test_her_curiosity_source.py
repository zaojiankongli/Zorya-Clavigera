"""她的好奇心得有个**真的来源**（P-50）。

规格 §2 的 curiosity_queue（想了解的东西）今天没有来源 ✓。这一片把**来源**装上：读完一份
被授权的材料之后，她若还剩一个问题没弄明白，就**把那一句问出来** ✓——它挂在**这份材料**
上 ✓（不是凭空想起的 ✓）。

两条纪律在这一条提示词里：

- **不知道就说不知道** ✓：没有就不写这一行 ✓，不许补一个像样的问题 ✓；
- **不许补充材料之外的事实** ✓（既有纪律 ✓）。

这一片只装**来源**；「她想知道的事」那个清单（读面）留到下一片 ✓ —— 那需要从她的
阅读产物里**派生**（Core 侧 ✓，界面不拥有状态 ✓）。
"""

from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
PROMPT_FILE = REPO / "core" / "src" / "sora" / "application" / "activity_model_step.py"


def test_the_reading_prompt_asks_what_is_still_unanswered() -> None:
    source = PROMPT_FILE.read_text(encoding="utf-8")
    assert "我还想知道" in source, (
        "her curiosity needs a real source: the question she still has after "
        "reading the material she was given"
    )
    assert "不知道就说不知道" in source, (
        "no open question is a valid answer; a made-up one is not"
    )


def test_the_story_prompt_does_not_ask_for_one() -> None:
    """A continuation is not a reading: only the reading leaves an open question."""
    source = PROMPT_FILE.read_text(encoding="utf-8")
    story_at = source.index('STORY_KIND: (')
    reading_at = source.index('READING_KIND: (')
    assert story_at < reading_at
    story_block = source[story_at:reading_at]
    assert "我还想知道" not in story_block
