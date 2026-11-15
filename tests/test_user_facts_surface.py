"""「她记得的关于你」要能看见、能改（P-171）。

Core 每次快照都推 `user_facts`（user 主语的 active 断言，有界）——而壳**从来没读过它**：
想知道她对你持有什么看法，只能**猜一个搜索词**。而「遗忘」那条路早就在了（`memory.forget` ✓）。

**能删不能看**是半个能力：审计的前提是**看得见全量**。这一片给：

- 记忆视图里一段「她记得的关于你」，来自快照，**不是**再发一条命令（快照已经有 ✓）；
- 每条一个「忘掉」→ **两段式**（第一次变「确定忘掉？」）→ `memory.forget`；
- 空的时候说「她还没记住关于你的事。」——**空就是空**，不装作在加载。

这些是**关于人的事实**，不是她的内在状态：显示它们不违反「不给内在状态打分」那条纪律。

本文件钉住：

- 快照的 `user_facts` 真的进了 store（`userFacts`），且**有上限**（20）；
- 面板有那三段 testid（列表 / 单条 / 忘掉），空态有独立 testid；
- 忘掉发的是**已声明**的 `memory.forget`，且成功后**从本地列表移除**；
- `App.vue` 把两者都接进去了（否则按钮是死的）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "shell" / "src" / "composables" / "useCompanion.ts"
PANEL = ROOT / "shell" / "src" / "components" / "SettingsPanel.vue"
ADMIN_DATA = ROOT / "shell" / "src" / "admin" / "useAdminMemory.ts"


def test_the_facts_reach_the_admin_layer_untruncated() -> None:
    store = STORE.read_text(encoding="utf-8")
    assert "export interface UserFact {" in store, "共享的 UserFact 形状被删掉了"
    data = ADMIN_DATA.read_text(encoding="utf-8")
    assert "const userFacts = ref<UserFact[]>([]);" in data
    # 截断在面板：数据层保留 Core 送来的整份（Core 自己已经限制到 200），
    # 面板才能说「还有 N 条」并提供展开。
    assert "userFacts.value = (payload.user_facts as UserFact[] | null) ?? [];" in data


def test_forgetting_uses_the_declared_command_and_reads_back() -> None:
    data = ADMIN_DATA.read_text(encoding="utf-8")
    assert '"memory.forget"' in data
    # 遗忘之后重读，不在本地先改：列表说的是 Core 记录的内容。
    assert "await refreshFacts();" in data


def test_the_panel_shows_them_and_asks_twice() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="user-facts"' in panel
    assert "'user-fact-' + fact.id" in panel
    assert "'user-fact-forget-' + fact.id" in panel
    assert 'data-testid="user-facts-empty"' in panel
    assert "她还没记住关于你的事。" in panel
    assert "if (factToForget.value !== factId) {" in panel, (
        "the first click must only arm the confirm"
    )


def test_the_memory_half_is_mounted_and_wired_in_the_admin_app() -> None:
    """记忆半块在管理端真实挂载：用户事实与好奇心走请求，设置半块仍留占位。"""

    admin = (ROOT / "shell" / "src" / "AdminApp.vue").read_text(encoding="utf-8")
    assert "import SettingsPanel" in admin, "记忆视图只有待接占位，用户点不到它"
    assert 'data-admin-panel="SettingsPanel"' in admin, "管理端没有记忆面板的内容块"
    assert 'mode="memory"' in admin, "记忆面板没有按记忆模式挂载"
    assert "useAdminMemory" in admin, "面板的数据层没有接上"
    data = (ROOT / "shell" / "src" / "admin" / "useAdminMemory.ts").read_text(
        encoding="utf-8"
    )
    for command in ("memory.working", "memory.forget", "curiosity.list"):
        assert f'"{command}"' in data, f"管理端没有调用 {command}"
    assert PANEL.is_file(), "记忆面板组件被删掉了"
    # 事实与好奇心只在一个地方：主窗组合式已经把这套读写交给管理端了。
    store = STORE.read_text(encoding="utf-8")
    for command in ("memory.working", "memory.forget", "curiosity.list", "curiosity.add"):
        assert f'"{command}"' not in store, (
            f"主窗组合式还在调用 {command}：记忆面板的数据层应该只在管理端"
        )


def test_the_admin_page_re_reads_memory_when_the_section_opens() -> None:
    """管理端是一扇常驻的窗：分区打开（或再点一次）时要重读，否则事实永远是旧的。"""

    admin = (ROOT / "shell" / "src" / "AdminApp.vue").read_text(encoding="utf-8")
    assert "function refreshSection(" in admin, "没有分区重读的入口"
    assert "watch(active, refreshSection);" in admin, "换分区时不重读"
    assert "if (id === active.value) refreshSection(id);" in admin, (
        "再点当前分区也是一次「再看一眼」，应当重读"
    )
    assert "refreshAdminFacts()" in admin and "refreshAdminCuriosities()" in admin
    assert "refreshAdminApprovals()" in admin


def test_a_failed_decision_or_answer_is_reported_after_the_reread() -> None:
    """refresh 开头会清空错误：先报错再重读，会让一次失败的采纳或回答看起来什么都没发生。

    这两个 catch 的读法因此是先重读、后写错误。
    """

    initiatives = (ROOT / "shell" / "src" / "admin" / "useAdminInitiatives.ts").read_text(
        encoding="utf-8"
    )
    assert (
        'await refresh();\n      error.value = "处理提议失败：" + errorText(cause);'
        in initiatives
    ), "decide 的失败要先重读再报错"

    settings = (ROOT / "shell" / "src" / "admin" / "useAdminSettings.ts").read_text(
        encoding="utf-8"
    )
    assert (
        'await refreshApprovals();\n      approvalsError.value = "处理工具请求失败："'
        ' + errorText(cause);'
        in settings
    ), "answer 的失败要先重读再报错"


def test_the_settings_half_is_mounted_and_wired_in_the_admin_app() -> None:
    """设置半块也接上了：待批准清单问 Core 要，连接内的观察如实不显示。"""

    admin = (ROOT / "shell" / "src" / "AdminApp.vue").read_text(encoding="utf-8")
    assert 'data-admin-mode="settings"' in admin, "管理端没有设置模式的记忆面板"
    assert "useAdminSettings" in admin, "设置半块的数据层没有接上"
    assert "data-admin-approvals-refresh" in admin, "没有刷新待批准清单的入口"
    data = (ROOT / "shell" / "src" / "admin" / "useAdminSettings.ts").read_text(
        encoding="utf-8"
    )
    for command in ("tool.approvals", "tool.approve", "tool.reject"):
        assert f'"{command}"' in data, f"管理端没有调用 {command}"
    # 跨层约定：回包按 approvals 键读，回答时把 operation_id 交回去。产生这一侧的
    # 形状由 tests/test_m1_tools.py 的 test_tool_approvals_replies_in_the_shape… 钉住。
    assert "payload.approvals" in data, "管理端没按回包的 approvals 键读"
    assert "operation_id: operationId" in data, "回答时没有把 operation_id 交给 Core"
    panel = PANEL.read_text(encoding="utf-8")
    assert "showToolObservations" in panel, "连接内的观察没有可关闭的开关"
    assert 'data-admin-panel="SettingsPanel"' in admin