"""The third error family: technical causes at direct boundaries (2026-10-19).

WHY THIS EXISTS
---------------
Two boundaries already had Chinese text gates:

* `test_core_error_text_covers_codes.py` -- IPC error CODES -> Chinese sentence;
* `gatewayErrorText` coverage -- the closed set of `gateway.status` error values.

A third family stayed raw and was only mentioned in passing:
`invoke(...)` rejections (Rust returns plain English: "write provider config failed",
"CryptProtectData failed"), Core **payload** fields (`voice.transcribe` error,
migration error), and renderer exceptions. Measured on this shell, those strings were
assigned straight into the alert refs the user reads.

The fix is the shape `ChannelsPanel` had already invented for its adopt failure:
`中文句子（技术原因：<raw>）`. `shell/src/lib/userFacingError.ts` is that shape once.

These assertions are static (like the two gates above): the shell has no component test
framework. The rendered half is covered by `shell/e2e/appearance.e2e.mjs`, which makes
`provider_config_get` throw a production-shaped English rejection and asserts the
visible text -- keep this file's journey check in sync with that step.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
LIB = SHELL / "src" / "lib"
HELPER = LIB / "userFacingError.ts"


def _read(relative: str) -> str:
    return (SHELL / relative).read_text(encoding="utf-8")


def test_the_helper_labels_the_raw_cause_instead_of_dropping_it() -> None:
    source = HELPER.read_text(encoding="utf-8")
    assert 'export const TECHNICAL_DETAIL_LABEL = "技术原因"' in source, (
        "the label is what separates the diagnosis from the sentence a user reads"
    )
    assert "export function describeTechnicalFailure" in source
    assert "return sentence;" in source, "a blank cause must not render an empty label"


def test_every_direct_boundary_goes_through_the_helper() -> None:
    boundaries = {
        # file -> (sentence, why this is a technical boundary)
        "src/components/ProviderConfig.vue": (
            "Provider 配置读取失败",
            "provider_config_get is a Tauri command; its rejection is Rust English",
        ),
        "src/components/SettingsPanel.vue": (
            "迁移包准备失败",
            "migration.prepare answers with a payload `error` field, not an IPC code",
        ),
        "src/composables/useBodySurface.ts": (
            "桌面窗口操作失败",
            "body_* are Tauri commands with English rejections",
        ),
    }
    for relative, (sentence, _why) in boundaries.items():
        source = _read(relative)
        assert "describeTechnicalFailure" in source, f"{relative} does not import the helper"
        assert sentence in source, f"{relative} lost its Chinese sentence: {sentence}"

    provider = _read("src/components/ProviderConfig.vue")
    assert provider.count("describeTechnicalFailure(") >= 2, (
        "load AND save are both direct invoke boundaries; one mapping is not the fix"
    )
    assert "error.value = String(" not in provider, (
        "ProviderConfig must not render a raw rejection anywhere"
    )

    body = _read("src/composables/useBodySurface.ts")
    assert "error.value = String(" not in body

    avatar = _read("src/components/AvatarStage.vue")
    assert avatar.count("describeTechnicalFailure(") >= 2, (
        "both the dynamic-import failure and the mount failure are renderer exceptions"
    )
    assert "error.value = String(" not in avatar

    # useCompanion 的 send() 拒绝时带的就是中文句子（describeCoreError），所以那里
    # 用 errorSentence 取 message（String(error) 会带上英文的 "Error: " 前缀）。
    # 直接 invoke 与载荷字段那几条才需要一句自己的中文，因此这里断言那四句在，
    # 不假设某种写法不出现。
    companion = _read("src/composables/useCompanion.ts")
    for sentence in (
        "读取 Core 状态失败",
        "重启 Core 失败",
        "无法开始录音",
        "语音识别失败",
    ):
        assert sentence in companion, f"useCompanion lost the Chinese sentence: {sentence}"

    channels = _read("src/components/ChannelsPanel.vue")
    assert "describeTechnicalFailure(\"渠道设置没能生效\"" in channels, (
        "the adopt failure must keep using the shared shape, not re-inline the label"
    )

    bridge = _read("src/lib/adminBridge.ts")
    assert "String(cause)" not in bridge, (
        "a non-Error throw would render as [object Object] in the admin error line"
    )
    assert "technicalDetail" in bridge, "adminBridge must reuse the shared renderer"


def test_the_journey_renders_the_mapped_sentence() -> None:
    """The static half alone would pass with a helper nobody calls with real data."""
    journey = (SHELL / "e2e" / "admin.e2e.mjs").read_text(encoding="utf-8")
    assert "read provider env failed" in journey, (
        "the journey must inject a production-shaped English rejection"
    )
    assert "Provider 配置读取失败" in journey, (
        "the journey must assert the Chinese sentence is RENDERED"
    )
    assert "技术原因" in journey, (
        "and that the raw cause is still visible, labelled -- dropping it would hide the diagnosis"
    )

def test_a_failed_restart_is_not_reported_as_a_failed_save() -> None:
    """配置已经写进去了：重启失败单独说，不要报成保存失败。"""

    source = _read("src/components/ProviderConfig.vue")
    restart_at = source.index("await props.restart();")
    catch_at = source.index("新配置已保存，但重启 Core 失败")
    assert restart_at < catch_at, "重启失败要落在重启那一句之后"
    assert "新配置已保存" in source

def test_a_failed_restart_in_the_channels_panel_is_not_a_failed_setting() -> None:
    """采纳已经写进本机配置：重启失败单独说，不要报成「设置没能生效」。"""

    source = _read("src/components/ChannelsPanel.vue")
    restart_at = source.index("await props.restart();")
    catch_at = source.index("渠道设置已保存，但重启 Core 失败")
    assert restart_at < catch_at, "重启失败要落在重启那一句之后"

def test_the_save_notice_is_only_claimed_after_a_successful_reread() -> None:
    """成功提示由重读结果决定：读不回来就不能同时挂「已保存并生效」。"""

    source = _read("src/components/ProviderConfig.vue")
    load_at = source.index("await load();", source.index("await props.restart();"))
    notice_at = source.index("已保存并重启 Core，新配置已生效")
    assert load_at < notice_at, "先重读，再决定是否报成功"
    assert "if (loadedOk.value) notice.value" in source
