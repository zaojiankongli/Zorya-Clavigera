"""她的作息：看得见，也改得了（P-146）。

生活卡一直收到 `workday: {start, end}` ✓（每个 `life.state` 载荷都带 ✓），
`life.workday.set` 也早就在协议里 ✓、Core 里带校验 ✓——但**壳里没有任何调用者** ✗：

- 一个人能改她的**例外**（今天休假 / 在忙）✓，却不能改她的**作息** ✗；
- 连「她的作息是几点到几点」都看不到 ✗——而她的上班/休息判断正是从这两个数来的 ✓。

这一片把入口放在**例外旁边** ✓（两者回答的是同一个问题：她今天在不在 ✓）。

本文件钉住：

- 卡片显示 `start–end` ✓，并能展开两个时间输入 + 保存 ✓；
- 保存发的是 `life.workday.set` ✓（命令名必须是 Core 真的分派的那一个 ✓，
  由 `test_shell_command_names` 再校验一层 ✓）；
- **本地只做形状检查** ✓（下班必须晚于上班 ✓），Core 的拒绝句子**照原样显示** ✓
  （不翻译、不再编一句 ✗）；
- 真浏览器旅程用**这个入口**把作息钉成 00:00–23:59 ✓（不再是第二条 WS ✓）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "shell" / "src" / "components" / "CompanionLifeCard.vue"
JOURNEY = ROOT / "shell" / "e2e" / "busy.e2e.mjs"


def test_the_card_shows_her_hours_and_can_change_them() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="life-workday"' in card
    assert 'data-testid="life-workday-start"' in card
    assert 'data-testid="life-workday-end"' in card
    assert 'data-testid="life-workday-save"' in card
    assert "{{ workdayLine }}" in card


def test_saving_sends_the_declared_command() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert '"life.workday.set"' in card
    assert "start: draftStart.value" in card
    assert "end: draftEnd.value" in card


def _save_workday() -> str:
    """`saveWorkday` 的正文：从签名到下一个 async function。

    断言落在这个函数里，而不是整份卡片：整文件出现一次正确写法时，同一个组件里
    任何别的错误行都能替这一条作证，于是「Core 的拒绝句子被吞掉」照样绿。
    """

    card = CARD.read_text(encoding="utf-8")
    signature = "async function saveWorkday()"
    rest = card[card.index(signature) + len(signature) :]
    following = rest.find("\nasync function ")
    return rest if following < 0 else rest[:following]


def test_the_shape_check_is_local_but_the_verdict_is_cores() -> None:
    body = _save_workday()
    assert "draftStart.value >= draftEnd.value" in body, (
        "a reversed workday would be sent to Core for no reason"
    )
    assert "errorSentence(cause)" in body, (
        "Core's own refusal must reach the person, not be swallowed"
    )


def test_the_journey_uses_this_entrance() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert '[data-testid="life-workday-save"]' in journey
    assert 'callCore("127.0.0.1", port, token, "life.workday.set"' not in journey, (
        "the journey went back to a second socket, which the card never sees"
    )