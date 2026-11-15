"""播出节奏的读数要有出口：管理端「推流与播出」把节目单、话题线、直播情节画出来。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"
SUMMARY = SHELL / "admin" / "BroadcastStageSummary.vue"
APP = SHELL / "AdminApp.vue"


def test_the_broadcast_section_mounts_the_stage_summary() -> None:
    """组件写好了没挂上去，等于没有出口。"""

    app = APP.read_text(encoding="utf-8")
    assert 'import BroadcastStageSummary from "./admin/BroadcastStageSummary.vue";' in app
    assert '<BroadcastStageSummary :send="send" :authed="authed" />' in app
    broadcast = app.split('data-admin-panel="CoPresencePanel"', 1)[1]
    assert broadcast.index("BroadcastStageSummary") >= 0


def test_the_stage_summary_separates_the_three_topic_states() -> None:
    """话题线的「没有这条节奏 / 还没起 / 进行中」必须读得出差别。"""

    summary = SUMMARY.read_text(encoding="utf-8")
    assert 'data-testid="stage-programme"' in summary
    assert 'data-testid="stage-topic"' in summary
    assert "不在这条节奏里" in summary
    assert "还没起" in summary
    assert "进行中" in summary
    assert 'data-testid="stage-live-story"' in summary
    assert 'data-testid="stage-viewers"' in summary
    assert 'data-testid="stage-obs"' in summary
    assert "没配置（不连播出软件）" in summary
    assert "配置有问题" in summary
    assert "已连上" in summary
    assert "没连上" in summary
    assert 'data-testid="stage-scene-switch"' in summary
    assert "场景切换：没接 OBS" in summary
    assert 'data-testid="stage-alerts"' in summary
    assert "警报：没接 OBS" in summary
    assert "正在显示" in summary


def test_a_failed_read_is_reported_not_rendered_as_empty() -> None:
    """读数没读到与「没有节目单」是两件事，前者要说话。"""

    summary = SUMMARY.read_text(encoding="utf-8")
    assert 'data-testid="broadcast-stage-error"' in summary
    assert 'role="alert"' in summary
    assert "errorSentence" in summary
    assert 'v-else-if="stage"' in summary
