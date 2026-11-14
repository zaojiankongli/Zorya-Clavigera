"""服务读数要读，不要猜（P-136）。

分离后服务状态搬到管理端概览页，从 `health.get` 的 `providers` 逐项渲染。
任何一格都不写死「未配置」；还没读到数据时说「尚未读到」，不猜。

本文件钉住：

- 概览页发 `health.get` 且把 `providers` 逐项列出；
- 没有硬编码的「未配置」单元格；
- 数据未到时两处都说尚未读到。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERVIEW = ROOT / "shell" / "src" / "admin" / "AdminOverview.vue"


def _overview() -> str:
    return OVERVIEW.read_text(encoding="utf-8")


def test_the_omni_row_reads_the_provider_status() -> None:
    # 分离后服务读数搬到管理端概览页，从 health.get 的 providers 逐项渲染。
    overview = _overview()
    assert 'props.request("health.get")' in overview, "概览页没有读服务健康"
    assert "statusEntries(health.value?.providers)" in overview, (
        "概览页没有把 providers 逐项列出来"
    )
    assert "未配置" not in overview, "读数不该硬编码未配置"


def test_the_omni_row_is_not_hardcoded() -> None:
    # 概览页逐项渲染 health.get 的 providers，任何一格都不该写死「未配置」。
    overview = _overview()
    assert '<span class="muted">未配置</span>' not in overview, (
        "概览页把某个 provider 写死成未配置了"
    )
    assert "providerRows" in overview, "概览页没有从 providers 生成行"


def test_an_unread_status_is_not_reported_as_unconfigured() -> None:
    # 未读到 health 时概览页说「尚未读到」，不猜「未配置」。
    overview = _overview()
    assert "尚未读到服务健康数据。" in overview
    assert "尚未读到自主状态数据。" in overview