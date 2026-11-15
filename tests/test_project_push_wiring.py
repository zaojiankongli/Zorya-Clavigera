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
    """读取还没回来时又来了推送：走合流队列，不直接丢弃。

    丢弃会让面板停在那次读取开始之前的状态上，而它看上去是刚更新过的。
    队列本身的行为（补一次、不并发、失败不卡住）由 tests/test_refresh_queue.py
    跑 node 验证；这里只钉住项目页确实用的是队列而不是自己写的分支。
    """

    source = _read("components/ProjectPanel.vue")
    assert 'from "../lib/refreshQueue"' in source
    assert "createCoalescingQueue(" in source
    assert "if (busy.value) return;" not in source, "忙就丢弃的分支不许再出现"


def test_the_window_binds_the_revision_into_the_panel() -> None:
    source = _read("AdminApp.vue")
    assert ':revision="projectRevision"' in source
    assert "session.bridge.onEvent(handler)" in source
