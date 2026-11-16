"""她的兴趣可以记下来（P-156）。

生活卡一直**显示**她的兴趣 ✓（`life.interests` ✓），`life.interest.add` 也一直在协议里 ✓、
Core 带校验 ✓（`label` 非空 ✓、`kind` 属于闭集 `hobby / work / taste / routine` ✓）——
但**壳里没有调用者** ✗：人只看得见，加不了 ✗。这是 P-155 账本里 6 条 gap 的第一条被关掉 ✓。

本文件钉住：

- 入口在自己的**一行**里 ✓：兴趣那一行只在「她已经有兴趣」时渲染 ✓，把入口放进去，
  想加**第一条**的人正好看不见它 ✗（这是 e2e 抓到的 ✓）；
- 命令名与 `kind` 是 Core 的闭集 ✓（`test_shell_command_names` 再校验 ✓）；
- 空 label 本地拒绝 ✓、Core 的拒绝句子照原样显示 ✓；
- 成功后用**回复里的** `life` 更新卡片 ✓（不自改内存 ✗）；
- 真浏览器旅程点一次，并看到新的兴趣出现在卡上 ✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "shell" / "src" / "components" / "CompanionLifeCard.vue"
JOURNEY = ROOT / "shell" / "e2e" / "busy.e2e.mjs"


def _card() -> str:
    return CARD.read_text(encoding="utf-8")


def _body(card: str, signature: str) -> str:
    """一个函数的正文：从签名到下一个 async function。

    断言必须落在**这个分支**上。整份文件里出现一次正确写法就通过，会让「另一个
    函数用了共享句子」替「这个分支也用了」作证——本文件里 `interestError` 有两处
    写入，旧的整文件断言正是这样被同文件另一处满足的。
    """

    start = card.index(signature) + len(signature)
    rest = card[start:]
    following = rest.find("\nasync function ")
    return rest if following < 0 else rest[:following]


def test_the_card_can_record_an_interest() -> None:
    card = _card()
    assert 'data-testid="life-interest-open"' in card
    assert 'data-testid="life-interest-label"' in card
    assert 'data-testid="life-interest-kind"' in card
    assert 'data-testid="life-interest-add"' in card
    assert '"life.interest.add"' in card


def test_the_kinds_are_cores_closed_set() -> None:
    card = _card()
    for value in ("hobby", "work", "taste", "routine"):
        assert f'value: "{value}"' in card, value
    assert 'interestKind = ref<string>("hobby")' in card


def test_the_entrance_is_not_inside_the_conditional_row() -> None:
    card = _card()
    # The interests row renders only when she already has some; the entrance must
    # live in a row of its own, or the first interest is unreachable.
    assert 'data-testid="life-interests-add"' in card
    row_start = card.index('data-testid="life-interests"')
    row_end = card.index("</div>", card.index("life-interests-add"))
    entrance = card.index('data-testid="life-interest-open"')
    assert row_start < row_end
    assert entrance > card.index('data-testid="life-interests-add"'), (
        "the add entrance drifted back inside the conditional interests row"
    )


def test_an_empty_label_is_refused_locally_and_cores_words_are_kept() -> None:
    body = _body(_card(), "async function addInterest()")
    assert "给她记一个具体的词" in body
    assert "errorSentence(cause)" in body, (
        "Core refuses an empty label and an unknown kind; its sentence must show"
    )


def test_the_journey_adds_one_and_sees_it() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert '[data-testid="life-interest-add"]' in journey
    assert "the new interest to appear on the card" in journey