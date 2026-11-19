# 管理端人物档案：读法由 node 行为检查，接线由源码 pin 钉住。
#
# memory.person 的应答读法（人物条目、同作用域的事实、这次读到的条数）是行为，
# 由 shell/e2e/adminMemoryData.test.mjs 直接 import 真实模块跑；页面接线是结构，
# 由下面的源码 pin 钉住：人物行有可点的「查看档案」，档案里列出条目与事实，
# 读失败留错误行而不是空档案，事实条数带上限说明。

from __future__ import annotations

from pathlib import Path

from node_runtime import find_node, run_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
ADMIN = SHELL / "src" / "admin"
SCRIPT = SHELL / "e2e" / "adminMemoryData.test.mjs"
PANEL = ADMIN / "AdminMemoryPanel.vue"
INSIGHTS = ADMIN / "AdminMemoryInsights.vue"
COMPOSABLE = ADMIN / "useAdminMemorySystem.ts"
DATA = ADMIN / "memoryData.ts"
JOURNEY = SHELL / "e2e" / "admin.e2e.mjs"


def test_the_check_and_the_surface_exist() -> None:
    for path in (SCRIPT, PANEL, INSIGHTS, COMPOSABLE, DATA, JOURNEY):
        assert path.exists(), f"{path} 是这条门禁的一部分"


def test_person_readers_behave() -> None:
    """跑 node：人物档案的读法、缺 id 的事实、缺 fact_count 与没读到。"""

    node = find_node()
    assert node, "这台机器上没有找到 node，人物档案读法没法验证"
    result = run_node(node, SCRIPT.relative_to(SHELL), cwd=SHELL, timeout_s=120)
    assert result.returncode == 0, (
        "adminMemoryData.test.mjs failed:\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )
    assert "ADMIN_MEMORY_DATA_OK" in result.stdout


def test_every_person_row_can_open_a_profile() -> None:
    """人物列表每一行都有「查看档案」，点开是一块独立档案。"""

    component = INSIGHTS.read_text(encoding="utf-8")
    assert "查看档案" in component
    assert "收起档案" in component
    assert "data-memory-person-open" in component, "人物行缺少可点的档案入口"
    assert 'data-memory-person-profile' in component, "档案面板没有挂载点"
    assert "data-memory-person-close" in component
    # 每一行都带自己的 id，档案入口点的是那一行，而不是列表里的第一行。
    assert ':data-memory-person-open="row.id"' in component
    assert "togglePerson(row.id)" in component


def test_the_profile_shows_the_person_fields_and_facts() -> None:
    """档案要显示名、关系、作用域、备注、创建时间，以及事实的叙述、类型、置信度、记录时间。"""

    component = INSIGHTS.read_text(encoding="utf-8")
    for hook in (
        "data-memory-person-name",
        "data-memory-person-relation",
        "data-memory-person-scope",
        "data-memory-person-notes",
        "data-memory-person-created",
        "data-memory-person-fact",
        "data-memory-person-fact-text",
        "data-memory-person-fact-confidence",
        "data-memory-person-fact-recorded",
    ):
        assert hook in component, f"档案缺少 {hook}"
    data = DATA.read_text(encoding="utf-8")
    assert "memoryTypeLabel(fact.type)" in component, "事实类型要用与条目一致的中文文案"
    assert "formatConfidence(fact.confidence)" in component
    assert "export type MemoryPersonFact" in data


def test_the_composable_asks_core_for_that_person() -> None:
    """读的是 memory.person 与 person_id，不是复用 insights 里的一份旧行。"""

    source = COMPOSABLE.read_text(encoding="utf-8")
    assert '"memory.person"' in source
    block = source[source.index("async function openPerson") :]
    block = block[: block.index("function closePerson")]
    assert "person_id: personId" in block
    assert "normalizePersonProfile" in block
    # 读失败要留错误行，且丢掉上一个人的档案，不让它挂在新名字下面。
    assert 'personError.value = "人物档案读取失败：' in block
    assert "personProfile.value = null" in block
    # 只让最新一次读取写回：连点两个人时先发后到不能把旧档案盖上去。
    assert "personTicket" in source
    assert "ticket !== personTicket" in block
    # 收起档案要作废在途读取。
    close = source[source.index("function closePerson") :]
    close = close[: close.index("async function refreshSuppressions")]
    assert "personTicket += 1" in close
    assert 'selectedPersonId.value = ""' in close


def test_a_failed_read_is_not_an_empty_profile() -> None:
    """读失败是错误行；档案里没有事实是另一句空态，两者不能混。"""

    component = INSIGHTS.read_text(encoding="utf-8")
    assert 'role="alert" data-memory-person-error' in component
    assert "data-memory-person-facts-empty" in component
    assert "这个人物名下还没有可读的事实" in component
    error_at = component.index("data-memory-person-error")
    empty_at = component.index("data-memory-person-facts-empty")
    assert error_at < empty_at, "错误行必须排在空事实之前，失败不能显示成空档案"
    # 整块洞见读失败时仍然不画人物名单，不存在「读取失败但列表为空」的假象。
    assert 'v-else-if="error"' in component


def test_the_fact_cap_is_disclosed() -> None:
    """事实有上限：Core 每条档案最多取 40 条，页面不能说成总数。"""

    data = DATA.read_text(encoding="utf-8")
    component = INSIGHTS.read_text(encoding="utf-8")
    assert "MEMORY_PERSON_FACT_LIMIT = 40" in data
    assert "MEMORY_PERSON_FACT_LIMIT" in component
    assert "条数不是这个人的事实总数" in component


def test_the_panel_passes_the_profile_surface_down() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert ':person-profile="personProfile"' in panel
    assert ':person-loading="personLoading"' in panel
    assert ':person-error="personError"' in panel
    assert ':selected-person-id="selectedPersonId"' in panel
    assert ':open-person="openPerson"' in panel
    assert ':close-person="closePerson"' in panel
    source = COMPOSABLE.read_text(encoding="utf-8")
    assert "personProfile," in source
    assert "openPerson," in source


def test_the_journey_opens_a_real_profile() -> None:
    """真实浏览器旅程必须点过档案，并核对 Core 的同一份 memory.person 应答。"""

    journey = JOURNEY.read_text(encoding="utf-8")
    assert '"memory.person"' in journey
    assert "data-memory-person-open" in journey
    assert "data-memory-person-fact" in journey
    assert "memory-person.png" in journey


def test_person_profile_shows_preferences() -> None:
    insights = (ADMIN / "AdminMemoryInsights.vue").read_text(encoding="utf-8")
    assert "data-memory-person-preferences" in insights
    data = (ADMIN / "memoryData.ts").read_text(encoding="utf-8")
    assert "MemoryPersonPreference" in data


def test_person_profile_shows_shared_events() -> None:
    insights = (ADMIN / "AdminMemoryInsights.vue").read_text(encoding="utf-8")
    assert "data-memory-person-shared" in insights
    data = (ADMIN / "memoryData.ts").read_text(encoding="utf-8")
    assert "MemoryPersonSharedEvent" in data


def test_person_profile_shows_shared_themes() -> None:
    insights = (ADMIN / "AdminMemoryInsights.vue").read_text(encoding="utf-8")
    assert "data-memory-person-themes" in insights
    data = (ADMIN / "memoryData.ts").read_text(encoding="utf-8")
    assert "MemoryPersonTheme" in data
