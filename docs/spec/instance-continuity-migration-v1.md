---
feature: instance-continuity-migration
status: detailed-design
updated: 2026-09-17
---

# 实例身份、迁移、分叉与退役 v1

## 1. 问题

用户拥有早空意味着可以备份、恢复和迁移。
但如果同一份备份同时在两台电脑上继续运行，就会出现两个拥有共同过去、
随后各自生活的实例。不能把它们粗暴合并后仍宣称是无缝的同一个她。

## 2. Identity 层级

```text
character_id       角色模板身份，例如早空
lineage_id         用户这位早空的连续谱系
instance_id        当前运行实例
device_id          当前设备
branch_id          发生分叉后的分支
```

同一 character 可以有多个用户实例；同一 lineage 正常情况下只有一个 active writer。

## 3. LineageManifest

```text
lineage_id
created_at
origin_install_id
persona_version
current_branch_id
active_writer_device
last_committed_sequence
state_root_hash
key_version
```

Manifest 由 Vault 签名/认证，防止误把不相关数据库合并。

## 4. 备份与恢复模式

### Replace Restore

用备份替换当前实例。当前数据先存安全回滚包。

### Clone for Inspection

只读打开旧备份，用于查看和导出，不产生新生活事件。

### Migrate

从旧设备迁移到新设备：

1. 旧实例进入 quiescing，CognitiveRuntime 停止新 cycle。
2. PrivacyVault 完成短事务、WAL checkpoint、对象提交和一致性 backup。
3. Retention 记录 tombstone watermark，Instance Continuity 生成 root hash。
4. 生成加密 migration package 和一次性 handoff token。
5. 新设备先以只读方式验证 Vault、schema、objects、root 和 lineage。
6. 新设备提交 handoff receipt 后成为 active writer。
7. 旧实例确认 receipt 后撤销 writer key/lease，进入 retired/read-only。

任一步失败都保留旧 writer，不允许两个实例因超时同时假设自己已接管。

### Fork

用户明确选择在两处独立继续。系统创建新 branch ID，并说明之后是两个分支。

## 5. Writer Lease

首版本地产品在两个完全离线副本之间**不能保证实时互斥**。
它只保证迁移协议中的 canonical writer epoch 轮换，以及两个分支再次接触、
导入或同步时检测分叉。产品不得声称旧设备离线时技术上无法继续写自己的副本。

迁移完成后：

- 新实例获得新的 `writer_epoch` 和写入认证材料。
- 旧 epoch 的本地提交在旧设备上可以存在，但不再被 canonical lineage 接受。
- 旧数据以后导入时只能作为候选新 branch，不能静默进入 canonical branch。

首版单机不需要在线远程租约，但迁移包声明 canonical active writer epoch。
未来多设备同步需要：

```text
lease_id
lineage_id
device_id
epoch
expires_at
```

没有有效 lease 的实例不能提交认知状态，只能只读或排队本地草稿。
该规则只在能访问共享 lease authority 的多设备模式成立；
纯离线首版依靠 epoch/branch 检测，而非不可实现的实时互斥。

## 6. 分叉检测

检测：

- 相同 lineage/branch 出现不连续 sequence。
- 两份状态拥有同一父 root 但不同后继。
- 恢复了旧备份后又保留新数据。

两个副本再次接触、导入或同步时发现分叉，停止自动合并并要求用户选择：

- 保留当前。
- 保留另一分支。
- 作为两个独立实例。
- 尝试受限合并。

## 7. 受限合并

允许自动合并：

- 不冲突的对象资产。
- 不同项目中的明确贡献。
- 外部公共知识缓存。

需要人工选择：

- 关系状态。
- 自我叙事。
- 相互矛盾的偏好和目标。
- 同一时期的活动与情绪。
- 工具副作用和承诺。

合并生成新的 Evidence：“用户选择合并这些分支”，不假装两个分支一直是同一主观经历。

## 8. 迁移后的表达

正常迁移：

- 可以自然表示“我们搬到这台电脑了”。
- 不把硬件变化当作人格变化。
- 首次检查能力和资源差异。

Fork：

- 新分支知道共同历史和分叉点。
- 不声称拥有另一分支之后的经历。

## 9. Persona 与模型变化

模型、声音、Live2D、设备变化不会改变 lineage。
Persona Constitution 的不兼容更新需要 identity migration proposal 和用户确认。

## 10. 退役与删除

状态：

```text
active
quiescing
transferred
read_only
forked
retired
destroyed
```

退役设备：

- 撤销 writer。
- 销毁本地 DEK 或清除数据。
- 保留用户选择的只读迁移凭证。
- 不再发送主动消息。

旧实例的 Vault 数据在用户确认新实例可用后才销毁；
“迁移完成”和“旧设备安全擦除”是两个独立步骤。

## 11. API

```text
get_lineage_manifest()
create_backup(mode)
prepare_migration(target)
accept_migration(package, token)
retire_instance(instance_id)
detect_fork(candidate_state)
fork_lineage(reason)
plan_merge(branches)
commit_user_selected_merge(plan)
open_backup_read_only(backup)
```

## 12. 失败模式

- 两台设备同时写同一 SQLite。
- 从旧备份恢复后静默覆盖新经历。
- 两个分支情绪/关系取平均。
- 换模型被解释为换人。
- 旧设备迁移后仍主动运行。
- 只复制 state.db，遗漏对象和墓碑。

## 13. 首版

- character/lineage/instance/device/branch ID。
- writer epoch 和旧 epoch 导入为 branch 的规则。
- Replace Restore、Read-only Inspection、Migrate。
- Handoff manifest 和 root hash。
- 旧实例退役。
- Fork 检测和明确分支。

自动多设备同步和复杂合并后置。

## 14. 验收

- 迁移到新设备后保持身份、记忆和关系；旧设备被正常退役后不再写入。
- 同一备份在两处离线启动不承诺即时互斥；再次导入/接触时必须检测潜在分叉。
- 旧备份不会静默覆盖更新数据。
- Read-only inspection 不产生 episode 和主动行为。
- 换 TTS/模型/Live2D 不改变 lineage。
