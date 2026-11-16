# G5 播出推进与警报的接线守卫：两者都是副作用型生产者，心跳不点名任何
# producer，只问登记表「现在该跑谁」。登记漏了一条 = 这个功能永远不跑，
# 而外面看不出来——场景不切、警报不亮、也没有报错。这条守卫钉住
# 「登记 + 依赖 + 存在条件」三件事。

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "core" / "src" / "sora" / "app.py"


def test_broadcast_scene_producer_is_registered_with_its_dependency() -> None:
    source = APP.read_text(encoding="utf-8")
    assert 'producer_id="broadcast_scene"' in source
    assert 'requires=("broadcast_sync",)' in source
    assert "broadcast_sync.step(now=now)" in source


def test_broadcast_alert_producer_is_registered_with_its_dependency() -> None:
    source = APP.read_text(encoding="utf-8")
    assert 'producer_id="broadcast_alert"' in source
    assert 'requires=("broadcast_alerts",)' in source
    # 观众池按单调时钟记事件；step 的 now 必须同一时间轴。
    assert "alerts.step(now=time.monotonic())" in source


def test_both_exist_only_when_obs_is_configured() -> None:
    """没有配 OBS 时两者整体不存在：不连、不猜，也不在心跳里空转。"""

    source = APP.read_text(encoding="utf-8")
    assert "BroadcastSync(programme, obs_controller)" in source
    assert "if obs_controller is not None and programme is not None" in source
    assert "BroadcastAlerts(gateway.audience, obs_controller)" in source
    assert "if obs_controller is not None" in source
