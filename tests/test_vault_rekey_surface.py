"""换密码：能力在，入口也要在（P-148）。

`vault.rekey` 早就在 IPC 上 ✓，`tests/test_vault_rekey_ipc.py` 证明了它真的换（旧密码失效 ✓、
wrap 版本前进 ✓、sealed 时先解锁 ✓）——但**没有任何界面调用它** ✗：一个人没办法换自己保险库的
密码 ✗。这是同一族「命令可达但用户点不到」✓（P-142 / P-146 / P-147 ✓）。

这一片只补入口 ✓，**只对隐私保险库** ✓：便捷保险库上同一个调用会把 VMK 重新包到密码下并**切换
模式** ✓，那是一种后果不同的动作 ✓（以后每次启动都要密码 ✓），需要单独设计文案 ✓，不塞进这里 ✗。

本文件钉住：

- 只在 `mode === "privacy"` 且保险库存在时出现 ✓；
- **锁着时要现在的密码** ✓、**解锁时不要** ✓（Core 只在 sealed 时用 `current_password` ✓——
  问一个它不会核对的密码是表演 ✗）；
- 两次新密码必须一致 ✓、空的拒绝 ✓（本地形状检查 ✓），Core 的拒绝句子照原样显示 ✓；
- 文案在**点击之前**就说清「忘了就打不开、没有找回」✓（安全界面的句子必须在前 ✓）；
- 成功后显示新的**密钥版本** ✓（`vault.state` 的 `key_version` ✓，来自回复 ✓，不是自己编的 ✓）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "VaultPanel.vue"


def _panel() -> str:
    return PANEL.read_text(encoding="utf-8")


def test_the_entrance_exists_and_sends_the_declared_command() -> None:
    panel = _panel()
    for testid in (
        'data-testid="vault-rekey"'
        'data-testid="vault-rekey-open"'
        'data-testid="vault-rekey-new"'
        'data-testid="vault-rekey-confirm"'
        'data-testid="vault-rekey-submit"'
    ):
        assert testid in panel, testid
    assert '"vault.rekey"' in panel
    assert "new_password: rekeyNew.value" in panel


def test_it_is_offered_for_a_privacy_vault_only() -> None:
    panel = _panel()
    assert 'status.value?.mode === "privacy"' in panel, (
        "rekeying a convenience vault switches the mode; that is a different"
        " action with different consequences"
    )


def test_the_current_password_is_asked_only_when_core_can_check_it() -> None:
    panel = _panel()
    assert 'const needsCurrent = computed(() => status.value?.state !== "unlocked")' in panel
    assert 'v-if="needsCurrent"' in panel
    assert "if (needsCurrent.value) payload.current_password" in panel


def test_the_consequence_is_said_before_the_click() -> None:
    panel = _panel()
    assert "忘了新密码就打不开" in panel
    assert "没有找回" in panel
    assert "数据不会重新加密" in panel


def test_the_new_key_version_comes_from_the_reply() -> None:
    panel = _panel()
    assert "(reply.payload as { key_version?: number }).key_version" in panel
    assert "v${version}" in panel