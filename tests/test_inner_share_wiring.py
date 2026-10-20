"""她的提议必须真的被心跳跑起来（inner-share producer 的接线守卫）。

心跳**不点名任何 producer**（architecture-evolution §A1）：它只问登记表「现在该跑谁」。
所以登记漏了一条 = 这个功能**永远不跑**，而外面看不出来——没有提议、没有卡片、也没有
报错。这条守卫钉住「登记 + 依赖」两件事。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "core" / "src" / "sora" / "app.py"
LOOP = ROOT / "core" / "src" / "sora" / "application" / "life_loop.py"


def test_the_producer_is_registered_with_its_dependencies() -> None:
    source = APP.read_text(encoding="utf-8")
    assert 'producer_id="inner_share"' in source, (
        "the heartbeat resolves producers through the registry -- an "
        "unregistered producer never runs and nothing says so"
    )
    assert 'requires=("initiatives", "inner")' in source, (
        "the producer needs the initiative store and her private space"
    )
    assert "run_inner_share_producer" in source


def test_the_kind_is_shared_with_the_surface() -> None:
    """The kind string is a contract between Core and the shell."""
    loop = LOOP.read_text(encoding="utf-8")
    assert 'INNER_SHARE_KIND = "inner_share"' in loop
    app = APP.read_text(encoding="utf-8")
    assert "INNER_SHARE_KIND" in loop
    assert "_run_inner_share" in app
