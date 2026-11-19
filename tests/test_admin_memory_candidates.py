# 管理端知识候选审核：读法由 node 行为检查，接线由源码 pin 钉住。
#
# 候选的字段读法（14 个字段、缺 candidate_id 的条目丢掉、缺字段保持缺失）是行为，
# 由 shell/e2e/adminMemoryData.test.mjs 直接 import 真实模块跑；页面接线是结构，
# 由下面的源码 pin 钉住：候选区在记忆洞见之后、抑制列表之前，两条命令真的被发出，
# 三种审核动作都走两步确认。

from __future__ import annotations

from pathlib import Path

from node_runtime import find_node, run_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
ADMIN = SHELL / "src" / "admin"
SCRIPT = SHELL / "e2e" / "adminMemoryData.test.mjs"
PANEL = ADMIN / "AdminMemoryPanel.vue"
CANDIDATES = ADMIN / "AdminMemoryCandidates.vue"
COMPOSABLE = ADMIN / "useAdminMemorySystem.ts"
DATA = ADMIN / "memoryData.ts"


def test_the_check_and_the_surface_exist() -> None:
    for path in (SCRIPT, PANEL, CANDIDATES, COMPOSABLE, DATA):
        assert path.exists(), f"{path} 是这条门禁的一部分"


def test_candidate_readers_behave() -> None:
    """跑 node：候选读法、文案与三种审核动作。"""

    node = find_node()
    assert node, "这台机器上没有找到 node，候选读法没法验证"
    result = run_node(node, SCRIPT.relative_to(SHELL), cwd=SHELL, timeout_s=120)
    assert result.returncode == 0, (
        "adminMemoryData.test.mjs failed:\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )
    assert "ADMIN_MEMORY_DATA_OK" in result.stdout


def test_the_panel_mounts_candidates_between_insights_and_suppressions() -> None:
    """候选区的位置是产品要求：记忆洞见之后、抑制列表之前。"""

    source = PANEL.read_text(encoding="utf-8")
    insights = source.index("<AdminMemoryInsights")
    candidates = source.index("<AdminMemoryCandidates")
    suppressions = source.index("<AdminMemorySuppressions")
    assert insights < candidates < suppressions, "候选区没有排在洞见与抑制列表之间"
    assert 'v-model:status="candidateStatus"' in source
    assert ":review=\"reviewCandidate\"" in source


def test_the_composable_sends_both_declared_commands() -> None:
    source = COMPOSABLE.read_text(encoding="utf-8")
    assert '"memory.candidates"' in source
    assert '"memory.review_candidate"' in source
    # 审核先问 Core 再重读：审核过的候选会离开待审核列表，页面不自己改行。
    review = source[source.index("async function reviewCandidate") :]
    review = review[: review.index("// 换作用域是一次新的范围读取")]
    assert review.index('"memory.review_candidate"') < review.index("refreshCandidates()")


def test_the_cap_is_disclosed() -> None:
    """这条读有上限，页面要说清最多显示几条，不假装知道总数。"""

    component = CANDIDATES.read_text(encoding="utf-8")
    data = DATA.read_text(encoding="utf-8")
    assert "MEMORY_CANDIDATE_LIMIT = 50" in data
    assert "MEMORY_CANDIDATE_LIMIT" in component
    assert "这一档共" in component or "这一档最多" in component


def test_a_failed_read_is_not_an_empty_list() -> None:
    """读失败要留错误行，不能显示成「这一档没有候选」。"""

    source = COMPOSABLE.read_text(encoding="utf-8")
    block = source[source.index("async function refreshCandidates") :]
    block = block[: block.index("async function runSearch")]
    assert 'candidatesError.value = "知识候选读取失败：' in block
    assert "candidates.value = []" in block
    component = CANDIDATES.read_text(encoding="utf-8")
    assert 'v-else-if="error"' in component, "错误行必须排在空状态之前"
    assert "这一档还没有知识候选" in component
    # 审核失败是这一次点击的结果，不能把这一档的行一起清掉。
    assert "candidateReviewError" in source
    assert "data-memory-candidate-review-error" in component


def test_every_review_action_goes_through_a_second_click() -> None:
    """通过、拒绝、撤回三种写都要两步确认。"""

    component = CANDIDATES.read_text(encoding="utf-8")
    data = DATA.read_text(encoding="utf-8")
    assert "MEMORY_CANDIDATE_ACTIONS" in data
    assert 'status: "approved"' in data
    assert 'status: "rejected"' in data
    assert 'status: "retracted"' in data
    assert "data-memory-candidate-arm" in component
    assert "data-memory-candidate-confirm" in component
    assert "data-memory-candidate-cancel" in component
    # 确认按钮的文案由被点的那个动作决定，三种动作共用同一个确认入口。
    assert "确认" in component and "armedAction" in component


def test_the_journey_reviews_real_candidates() -> None:
    """真实浏览器旅程必须点过三种审核，并核对 Core 的状态。"""

    journey = (SHELL / "e2e" / "admin.e2e.mjs").read_text(encoding="utf-8")
    assert "memory.candidates" in journey
    for status in ("approved", "rejected", "retracted"):
        assert 'data-memory-candidate-arm="' + status + '"' in journey, status
    assert "world.claim.list" in journey, "通过之后要核对陈述真的写进了世界知识"


def test_candidates_panel_has_pagination() -> None:
    component = CANDIDATES.read_text(encoding="utf-8")
    assert "data-memory-candidates-pager" in component
    assert "data-memory-candidates-previous" in component
    assert "data-memory-candidates-next" in component
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "nextCandidates" in composable
    assert "previousCandidates" in composable


def test_review_reason_can_be_typed() -> None:
    component = CANDIDATES.read_text(encoding="utf-8")
    assert "data-memory-candidate-reason-input" in component
    assert "reviewReason" in component
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "reason: reason.trim()" in composable


def test_expired_status_is_selectable() -> None:
    component = CANDIDATES.read_text(encoding="utf-8")
    assert '"expired"' in component
    data = DATA.read_text(encoding="utf-8")
    assert "已过期" in data
