# 项目页收到 project.updated 会重新读取：三段连接少一段，这一页又回到「要点刷新才更新」。

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"


def _read(relative: str) -> str:
    return (SHELL / relative).read_text(encoding="utf-8")


def test_the_admin_subscribes_to_project_updated() -> None:
    source = _read("admin/useAdminProjects.ts")
    assert 'if (type === "project.updated")' in source
    assert "projectRevision.value += 1" in source


def test_the_panel_refreshes_when_the_revision_moves() -> None:
    source = _read("components/ProjectPanel.vue")
    assert "watch(() => props.revision" in source


def test_a_push_during_a_read_is_coalesced_not_dropped() -> None:
    """读取还没回来时又来了推送：要记下来补一次，不能直接丢弃。

    丢弃会让面板停在那次读取开始之前的状态上，而它看上去是刚更新过的。
    """

    source = _read("components/ProjectPanel.vue")
    assert "refreshPending.value = true" in source
    assert "if (refreshPending.value)" in source
    # 补的那一次发生在这次结束之后，而不是在 busy 还立着的时候。
    tail = source[source.index("if (refreshPending.value)") :][:160]
    assert "refreshPending.value = false" in tail
    assert "void refresh()" in tail


def test_the_window_binds_the_revision_into_the_panel() -> None:
    source = _read("AdminApp.vue")
    assert ':revision="projectRevision"' in source
    assert "session.bridge.onEvent(handler)" in source
