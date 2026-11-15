# 合流队列的门禁：读取进行中来的请求不许被丢弃（节点行为检查）。
#
# shell/e2e/refreshQueue.test.mjs 直接 import 纯模块 src/lib/refreshQueue.ts，
# 用真实计时验证三件事：进行中来的请求会补一次、同一时刻只跑一轮、一次失败不把
# 队列卡住。接线（项目页用它替掉自己手写的丢弃分支）由下面的源码 pin 钉住。

from __future__ import annotations

from pathlib import Path

from node_runtime import find_node, run_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
SCRIPT = SHELL / "e2e" / "refreshQueue.test.mjs"
HELPER = SHELL / "src" / "lib" / "refreshQueue.ts"
PANEL = SHELL / "src" / "components" / "ProjectPanel.vue"


def test_the_queue_check_exists() -> None:
    assert SCRIPT.exists(), f"{SCRIPT} is the check itself"
    assert HELPER.exists(), f"{HELPER} is the module under test"


def test_the_queue_coalesces_instead_of_dropping() -> None:
    """跑 node：三次请求合成两轮，进行中的那次补读，失败不卡队列。"""

    node = find_node()
    assert node, "这台机器上没有找到 node，合流队列的行为没法验证"
    result = run_node(node, SCRIPT.relative_to(SHELL), cwd=SHELL, timeout_s=120)
    assert result.returncode == 0, (
        "refreshQueue.test.mjs failed:\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )
    assert "refresh queue behaviour ok" in result.stdout


def test_the_project_panel_uses_the_queue_instead_of_its_own_flag() -> None:
    """项目页不许再手写「忙就丢弃」的分支——那份逻辑只有一处声明。"""

    source = PANEL.read_text(encoding="utf-8")
    assert 'from "../lib/refreshQueue"' in source
    assert "createCoalescingQueue(" in source
    assert "refreshPending" not in source, "手写的补读标记已经由队列取代"


def test_a_refresh_after_a_state_change_goes_through_the_queue() -> None:
    """采纳身份之后的那次重读不能落在「忙就丢弃」的分支上。

    它是状态变更的结果，被丢掉就意味着面板停在采纳之前的状态上。
    """

    source = (SHELL / "src" / "components" / "ChannelsPanel.vue").read_text(
        encoding="utf-8"
    )
    assert 'from "../lib/refreshQueue"' in source
    assert "createCoalescingQueue(" in source
    assert "await refresh();" in source, "采纳之后仍要重读"
    assert "busy.value) return;" not in source, "忙就丢弃的分支不许再出现"
