from __future__ import annotations

import pytest

from sora.memory.text import bigram_overlap


@pytest.mark.parametrize(
    ("query", "haystack"),
    [
        ("我喜欢什么", "user喜欢咖啡"),
        ("我爱喝啥", "user爱喝咖啡"),
        ("你喜欢什么", "user喜欢喝茶"),
    ],
)
def test_spoken_short_questions_match_their_content(query: str, haystack: str) -> None:
    assert bigram_overlap(query, haystack) is True


@pytest.mark.parametrize(
    ("query", "haystack"),
    [
        ("在吗", "user喜欢咖啡"),
        ("哦", "user喜欢咖啡"),
        ("嗯嗯", "user喜欢咖啡"),
        ("你好", "user喜欢咖啡"),
        ("好的", "user喜欢咖啡"),
        ("我来了", "（下面几条是刚才发来的消息）"),
        ("你叫什么", "（下面几条是刚才发来的消息；……什么……）"),
    ],
)
def test_chatter_does_not_match(query: str, haystack: str) -> None:
    assert bigram_overlap(query, haystack) is False


def test_numbered_fact_query_does_not_flood_the_fact_pool() -> None:
    """「食物0」不能靠单个「食物」命中五十条「用户喜欢食物N」。

    精确命中由 store 的 exact 子串路径负责；bigram 路径一条都不能放进来。
    """

    facts = [f"用户喜欢食物{index}" for index in range(50)]
    assert sum(bigram_overlap("食物0", fact) for fact in facts) == 0


def test_no_content_bigrams_means_no_match() -> None:
    assert bigram_overlap("什么什么", "user喜欢咖啡") is False
