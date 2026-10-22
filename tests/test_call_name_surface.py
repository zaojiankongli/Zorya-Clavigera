"""设置里的称呼入口真的存在（P-119 / 审计 G-03 的最后一块）。

Core 的两条命令与"一条事实"的设计由 `tests/test_call_name_setting.py` 钉住；
这一份只钉壳：**卡片真的挂上去了**、**两条命令都被调用**、**文案说清楚聊天会覆盖它**。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"


def _read(relative: str) -> str:
    return (SHELL / relative).read_text(encoding="utf-8")


def test_the_address_card_is_rendered_in_the_chat_column() -> None:
    app = _read("App.vue")
    assert 'from "./components/AddressCard.vue"' in app
    assert "<AddressCard" in app
    assert ':send="send"' in app
    assert app.index("<AddressCard") > app.index('id="shared-things"')


def test_the_card_calls_core_and_admits_chat_still_wins() -> None:
    card = _read("components/AddressCard.vue")
    assert 'relationship.call_name.get' in card
    assert 'relationship.call_name.set' in card
    assert 'data-testid="address-card"' in card
    assert 'data-testid="address-input"' in card
    assert 'data-testid="address-save"' in card
    # The user must be told where the authority really is.
    assert "聊天里" in card and "覆盖" in card
