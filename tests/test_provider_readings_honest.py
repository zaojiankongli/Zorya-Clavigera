"""设置里的读数要读，不要猜（P-136）。

「模型与声音」那一栏把四个状态并排放在用户眼前 ✓：对话、每个 profile、语音 / TTS、
**实时多模态 / Omni** ✓。前三行都来自真实读数 ✓，**Omni 那一行是硬编码的「未配置」** ✗——
即使 Omni **已经配置** ✓，页面仍然说未配置 ✗。

这不是排版问题 ✓：`health.providers.omni` 一直是 `configured` / `disabled` ✓（
`resolve_provider_status()` 在 Omni 设置存在时就写 configured ✓），壳只是从来没读它 ✗。

这一片：`omniLabel` 从 `health.providers.omni` 读 ✓（`configured` → 已配置 ✓、
`needs_profile` → 已设 Key，未开启档位 ✓、`disabled` → 未配置 ✓）；**还没读到 health 时**
说「尚未读取」✓ 而不是猜「未配置」✗。同一栏的「对话」行原本在 health 未到时也会落到
「未配置」✗，一并改成「尚未读取」✓。

本文件钉住：

- Omni 行绑定 `omniLabel` ✓、`omniLabel` 读 `providers.omni` ✓；
- Omni 行**不再**硬编码「未配置」✓；
- 未读到 health 时两行都说「尚未读取」✓（不猜）✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "shell" / "src" / "App.vue"


def _app() -> str:
    return APP.read_text(encoding="utf-8")


def test_the_omni_row_reads_the_provider_status() -> None:
    app = _app()
    assert "providers.omni" in app, "the settings page never reads the Omni status"
    assert "const omniLabel = computed" in app
    assert "{{ omniLabel }}" in app


def test_the_omni_row_is_not_hardcoded() -> None:
    app = _app()
    assert '<span>实时多模态 / Omni</span><span class="muted">未配置</span>' not in app, (
        "the Omni row is hardcoded again: it says 未配置 even when Omni is configured"
    )


def test_an_unread_status_is_not_reported_as_unconfigured() -> None:
    """Before health answers, 「未配置」 is a guess; 「尚未读取」 is the truth."""

    app = _app()
    assert "尚未读取" in app
    # The two labels that used to fall back to 未配置 before the first read.
    assert app.count("尚未读取") >= 2