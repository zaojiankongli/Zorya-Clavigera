"""她怎么变成现在这样：身份版本可看、可回退（P-153）。

她的身份是**一版一版**记下来的 ✓（11.9：append-only ✓、drift-linked ✓），`identity.history` /
`identity.revert` 都在 IPC 上 ✓、Core 里也带规则测试 ✓——但**壳里没有任何调用者** ✗：

- 一个人看不见她**怎么**变成现在这样的 ✗；
- 也不能回到某一版 ✗（`revert` 的语义是**追加**一个新版本 ✓，不删历史 ✓）。

这一片补一个读取 + 一个两步回退 ✓。

本文件钉住：

- 两个命令名都是声明的 ✓（`test_shell_command_names` 再校验 ✓）；
- **「在问」与「在发」是两个状态** ✓：把它们合并，确认点击会被自己的守卫挡住 ✓
  （这是 e2e 抓到的真 bug ✓）；
- 回退的文案**说明历史不会删** ✓；
- 回执的版本号取自 `reverted.version` ✓（载荷是 `{reverted: {...}}` ✓，早先读错了键 ✗）；
- 最新一版**没有**回退按钮 ✓（回到自己是没有意义的 ✓）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "SettingsPanel.vue"
JOURNEY = ROOT / "shell" / "e2e" / "ui.e2e.mjs"


def _panel() -> str:
    return PANEL.read_text(encoding="utf-8")


def test_the_history_is_readable_and_revertible() -> None:
    panel = _panel()
    assert '"identity.history"' in panel
    assert '"identity.revert"' in panel
    assert 'data-testid="identity-history"' in panel
    assert 'data-testid="identity-version"' in panel
    assert 'data-testid="identity-revert"' in panel
    assert 'data-testid="identity-revert-confirm"' in panel


def test_asking_and_sending_are_two_states() -> None:
    panel = _panel()
    assert "const confirmingVersion = ref<number | null>(null)" in panel
    assert "const revertingVersion = ref<number | null>(null)" in panel
    assert 'v-if="confirmingVersion !== row.version"' in panel
    assert '@click="confirmingVersion = row.version"' in panel
    assert "confirmingVersion.value = null;" in panel, (
        "the confirm click must clear the ask before sending"
    )


def test_the_copy_says_history_survives_a_revert() -> None:
    panel = _panel()
    assert "不会抹掉历史" in panel
    assert "旧的版本都还在" in panel


def test_the_receipt_version_comes_from_the_reverted_key() -> None:
    panel = _panel()
    assert "(reply.payload as { reverted?: { version?: number } }).reverted?.version" in panel, (
        "the reply wraps the result: {reverted: {...}} -- reading .version read undefined"
    )


def test_the_current_version_offers_no_revert() -> None:
    panel = _panel()
    assert "row.version === identityCurrent" in panel
    assert "现在就是这一版。" in panel


def test_the_journey_reverts_through_the_card() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert 'data-testid="identity-history"' in journey
    assert 'getByTestId("identity-revert-confirm")' in journey
    assert "旧的版本都还在" in journey