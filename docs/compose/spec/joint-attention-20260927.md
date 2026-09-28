---
feature: joint-attention-copresence-vertical
status: in-progress
updated: 2026-09-27
roadmap: 11.8
---

# 11.8：实际形象、窗口迁移与安静共处 — 首个纵向

## [S1] Problem

形象与窗口部分已有可用资产：Cubism 5 渲染器 + 独角兽模型资源、
`AvatarRenderer` 端口、语义 `PresentationState`、Rust 侧主/浮窗 body
lease（切换/穿透/置顶/隐藏，失败回滚）。但 11.8 的核心承诺未落地：

- 没有任何 JointAttentionSession / CoPresenceSession——早空说不出
  「我们一起看」，也没有安静共处的显式状态；
- focus 共处模式不存在，主动候选的 quiet-hours/budget 与「用户正在
  专注」无关；
- 资产授权、口型 speaking 生命周期、干净机窗口实测仍是外部条件。

本片完成事实层首个纵向：共同注意的真值边界（schema 级）+ 共处模式
（focus 接入 initiative 闸门）+ 壳内显式共处入口与退出。

## [S2] Design

### 迁移 0029（core/src/sora/store/db.py）

```text
joint_attention_sessions（target_ref/type、initiator、purpose、
    user_ack_state、joint_ack_evidence_id、shared_context、
    last_joint_signal、status；idx status+started_at）
joint_ack_evidence（user_action、target_ref/revision、explicitness、
    valid_from/until、source_event_id）
copresence_sessions（mode、declared_activity、interaction_level、
    end_reason；idx status+started_at）
```

真值边界在 schema 层：进入 `jointly_attending` 的唯一路径是持有
`joint_ack_evidence_id`——弱情境信号（窗口前台、停留时长）在应用层即被
拒绝，无法越过。

### JointAttentionStore（core/src/sora/application/copresence.py）

- `propose(target_ref, target_type, purpose)`：target_type 封闭集合
  （conversation_topic / document_range / project_artifact，spec 第 14 节
  首版范围）；初始 `awaiting_ack`；
- `commit_joint_ack(...)`：**唯一**进入 `jointly_attending` 的路径；
  explicitness 只接受 `explicit` / `in_app_action`（窗口前台等弱信号
  显式枚举值即被拒），写 evidence 后绑定 session；
- `set_status()`：拒绝直接跳到 `jointly_attending`（错误信息指向
  `commit_joint_ack`）；
- `active_sessions()`：非终态会话列表。

### CoPresenceStore

- `start(mode)`：mode 封闭集合 focus / ambient / shared_break /
  sleep_timer；同一时间只有一个 active 会话（新模式 supersede 旧模式，
  end_reason='superseded'）；
- `end(reason)` / `active()`：退出与查询；退出共处不写任何关系负面更新
  （spec 第 15 节，由「不更新」保证——共处状态不进 appraisal/relationship）。

### focus 模式接 initiative 闸门

`initiative.arbitrate` 处理器在仲裁前查询 `copresence.active()`：
`mode == "focus"` 时强制 `busy=True`——专注共处延迟主动候选（spec 第 15 节），
且壳的 busy 标志无法覆盖这一 Core 决策。

### 壳侧

`CoPresencePanel.vue`（导航「共处」）：四张模式卡片 + 当前模式卡
（图标/提示语/「退出共处」按钮）；提示文案明确「随时退出，不产生任何
负面记录」。

## [S3] Scope / Out of Scope

### In scope

- migration 0029 + 双 store + 6 条 IPC + 协议生成；
- 共同注意真值边界（schema + 应用层双重强制）；
- focus/ambient 等 4 种共处模式与单会话语义；
- focus 模式延迟主动候选（Core 侧强制）；
- 壳共处入口与退出。

### Remaining out of scope

- Cubism 真实资产授权与口型 speaking 生命周期（11.7 的队列已有 lip_sync
  字段，渲染联动待真实资产）；
- Referential Act 高亮、SharedActivityState、共同阅读进度（spec 第 4-6 节）；
- 干净 Windows 多窗体实测、主/浮窗双实例渲染资源验证；
- 共同经历 → Episode 的认定（等 M1 JointAttention 契约全量落地）。

## [S4] Files

- `core/src/sora/store/db.py`（migration 0029）
- `core/src/sora/application/copresence.py`（新增）
- `core/src/sora/ipc/server.py`（6 条命令 + focus gate）
- `core/src/sora/protocol/messages.py` + `packages/protocol/src/envelope.ts`
- `shell/src/components/CoPresencePanel.vue` + `App.vue`
- `tests/test_joint_attention_copresence.py`（8 项）

## [S5] Verification

```text
tests/test_joint_attention_copresence.py: 8 passed
（awaiting_ack 初始态、弱信号拒绝且状态不变、显式 ack 提交 evidence、
 set_status 无法绕过 ack、未知 target 拒绝、共处单会话 supersede/退出、
 未知模式拒绝、focus store 契约）
shell_build.py: SHELL_BUILD_OK
e2e_memory.py: 8 steps PASS
```

### 已知边界

- 真实多窗体渲染与干净机实测未做；
- 主动候选在 focus 下的「延迟后补投递」（unlock 后重新 arbiter）依赖
  壳在退出共处后重新拉取提议列表，未做自动补投。

下一步：SharedActivityState 与共同阅读（spec 第 4-6 节）；真实资产口型
联动；随后 11.9 有证据的成长。
