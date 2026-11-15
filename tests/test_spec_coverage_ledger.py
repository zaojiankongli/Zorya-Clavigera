"""规格覆盖面清点：这十轮逐条对照的结果集中在这里，作为可核对的清单。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TESTS = REPO / "tests"

#: 规格里可判定条目 -> 守着它的用例文件。缺一个就让下面那条断言红。
COVERAGE = {
    "§2.1 情绪由事件意义驱动": "test_emotion_is_event_driven.py",
    "§2.2 后台思考不必立即通知": "test_inner_thoughts_do_not_self_announce.py",
    "§2.2 共享状态但不争抢发言": "test_shared_state_no_turn_stealing.py",
    "§3.1 虚拟叙事与真实成果分开": "test_virtual_versus_real_activity.py",
    "§3.1 关于你的记忆与她自己的生活分开": "test_her_life_and_your_memory_stay_apart.py",
    "§3.1 删除后各面一起失效": "test_forget_covers_live_surfaces.py",
    "§3.1 删除后向量车道不再命中": "test_forget_reaches_the_vector_lane.py",
    "§3.1 证据不足时承认不确定": "test_uncertainty_is_admitted.py",
    "§3.2 分歧四步": "test_disagreement_to_agreement_chain.py",
    "§4.1 活动要有真实产物": "test_activity_executors_are_declared.py",
    "§4.2 项目进度由应用保存": "test_project_progress_is_application_owned.py",
    "§4.2 半截稿不喂回模型": "test_checkpoint_is_not_fed_back.py",
    "§5 界面用她自己的话": "test_companion_copy_has_no_system_vocabulary.py",
    "§5 管理面板与交流分开": "test_admin_is_separate_from_chat.py",
    "§5 不把数值变成仪表盘": "test_numbers_stay_off_the_companion_cards.py",
    "§5 开关互不牵连": "test_switches_are_independent.py",
    "§6 关系不提升工具权限": "test_tool_permission_is_not_relationship_dependent.py",
    "§6 默认感知不越界": "test_presence_is_not_an_inference.py",
    "§7 提醒旧事要能指出来源": "test_memory_runtime.py",
    "§7 共同项目重启后恢复分歧与下一步": "test_shared_project_lifecycle.py",
    "§7 纠正偏好后采用新偏好": "test_memory_retrieval.py",
    "§7 情绪不被无限放大": "test_emotion.py",
    "§7 故障明确降级": "test_vector_failure_is_degradation.py",
    "§8 当前不做的边界": "test_section_8_boundaries_hold.py",
    "§12 遗忘不等于删除": "test_forgetting_is_not_deletion.py",
    "§13 前瞻记忆错过即过期": "test_prospective_memory_semantics.py",
    "§8.3 巩固要有证据": "test_consolidation_needs_evidence.py",
    "§12 边界记录是界线不是过滤器": "test_boundary_record_is_a_line_not_a_filter.py",
    "§10.2 词面走 FTS5 那张表": "test_lexical_channel_is_the_fts5_table.py",
}


def test_every_spec_clause_has_a_named_fence() -> None:
    """每条可判定条目都点得出一个文件；文件不在就红。"""

    missing = [
        f"{clause} -> {name}"
        for clause, name in COVERAGE.items()
        if not (TESTS / name).exists()
    ]
    assert not missing, f"这些条目引用的用例文件不存在：{missing}"


def test_the_fences_are_not_all_the_same_file() -> None:
    """覆盖清点不能靠一个文件顶掉全部条目。"""

    names = list(COVERAGE.values())
    assert len(set(names)) >= 15, f"覆盖清点里只有 {len(set(names))} 个不同文件"
