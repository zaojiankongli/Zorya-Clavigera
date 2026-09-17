---
feature: retention-capacity
status: detailed-design
updated: 2026-09-16
---

# 长期容量、保留与冷归档 v1

## 1. 目标

早空应当能运行多年，而不是几个月后数据库、索引、反思和媒体无限增长。
容量治理不能简单按时间删除“人的记忆”，需要区分：

- 原始证据。
- 当前有效认知状态。
- 历史版本。
- 派生索引。
- 媒体资产。
- 可重建缓存。

## 2. 数据类别

| 类别 | 权威性 | 默认处理 |
|---|---|---|
| 当前身份/关系/目标 | 当前权威 | 热数据 |
| 最近对话与事件 | 原始证据 | 热/温 |
| 历史 Evidence | 原始证据 | 温/冷，按策略 |
| Episode/Assertion/Appraisal | 派生或主观状态 | 当前版本热，旧版本温/冷 |
| Retrieval/Decision Trace | 诊断数据 | 采样或有限保留 |
| Vector/FTS | 可重建索引 | 热，按当前有效内容 |
| 媒体/附件 | 用户资产 | 按引用和策略 |
| 模型权重/缓存 | 可下载/可重建 | 独立容量 |

## 3. 热温冷层

初始建议，最终由目标用户数据实测调整：

```text
Hot   最近 90 天 + 所有当前有效状态
Warm  90 天至 1 年的完整证据和常用资产
Cold  超过 1 年的不可变历史分片和低频对象
```

时间不是唯一条件。以下始终保持可快速访问：

- 当前偏好和约定。
- 未完成意图。
- 活跃项目。
- Constitution 和身份主题。
- 用户固定保留的经历。

## 4. CapacityModel

```text
daily_event_count
average_event_bytes
derived_node_ratio
index_amplification
saved_audio_minutes
image_attachment_bytes
trace_sampling_rate
cache_budget
```

设置页基于真实数据展示：

- 当前年化增长。
- 一年和五年预测区间。
- SQLite、对象、资源、缓存、日志分别占用。
- 哪些数据可以安全清理。

预测不是承诺；数据模式变化后重新计算。

## 5. 派生节点增长控制

每个派生节点有幂等键：

```text
source_set_hash
derived_type
schema_version
model_profile_version
policy_version
```

规则：

- 相同来源和版本不重复生成。
- 只索引当前有效版本。
- 旧 reflection/assertion 进入温/冷层。
- 同一 EvidenceCluster 的反思有 cooldown 和数量预算。
- 每日按节点数、字节和模型调用三重限制。
- 删除/失效通过反向依赖图处理。

## 6. Trace 保留

完整 Retrieval/Decision trace 对调试有价值，但增长很快：

- 最近窗口保留完整 trace。
- 长期保留结构化统计和高影响样本。
- 用户纠正、工具副作用、关系冲突和删除操作固定保留审计摘要。
- Prompt 原文和完整候选列表不默认永久保留。

抽样策略不能影响用户要求查看某次重要决定的来源链。

## 7. 压缩

允许：

- JSON 字段压缩。
- 冷 evidence 分片压缩。
- 媒体无损/用户允许的有损转码。
- 重建可重建索引。

不允许：

- 用摘要替代唯一原始证据。
- 删除来源后只保留无依据反思。
- 将多个有冲突的 assertion 压成一个结论。

## 8. SQLite 生命周期

首版保持一个主 `state.db`，不要因理论担忧过早分库。

维护：

- WAL checkpoint。
- `PRAGMA optimize`。
- 数据库和索引完整性检查。
- 受控 backup API 快照。
- 删除后的维护窗口。

考虑年度历史分片的触发条件：

- `state.db` 超过实测容量阈值。
- 备份/恢复持续超出目标时间。
- VACUUM 无足够临时空间或耗时不可接受。
- checkpoint/query p95 持续超预算。
- 冷历史显著影响启动和迁移。

分片只移动不可变历史；当前状态、引用目录、墓碑和路由表保留主库。

## 9. Cold Archive

```text
archive_id
time_range
schema_version
encryption_key_version
manifest
object_refs
root_hash
stable_record_id_namespace
deletion_tombstone_watermark
mounted_state
```

冷档案：

- 加密。
- 只读挂载。
- 可按需检索。
- 有 schema reader 版本。
- 删除墓碑可传播。

任何挂载查询都必须叠加主库墓碑目录和当前 access policy。
墓碑目录不可用、archive 水位无法验证或 schema reader 不支持墓碑过滤时，
必须拒绝挂载，不能降级为无过滤的只读查询。

“想起很久以前的事”可以异步挂载冷档案；当前回复等待或先说明需要查找，
不能因为冷层暂未加载就编造。

## 10. RetentionPolicy

用户按类别设置：

```text
forever
30_days
90_days
365_days
custom
keep_until_project_end
manual_only
```

类别：

- 消息。
- 原始工具结果。
- 屏幕/音频感知。
- 保存的媒体。
- 派生记忆。
- 日记。
- 日志/trace。
- 备份。

固定保留的具体经历覆盖类别默认策略。

## 11. 删除与备份

数据过期：

1. 标记不可访问。
2. 级联失效派生节点。
3. 删除索引和缓存。
4. 写墓碑。
5. 后台物理删除。
6. 等待备份过期/重写。

用户界面先预览影响：

- 将删除哪些原始内容。
- 哪些记忆和关系解释会失去来源。
- 哪些项目资产受影响。
- 备份中何时消失。

## 12. 媒体容量

音频、截图和模型权重单独预算：

- TTS cache 默认 TTL/LRU。
- 未明确保存的麦克风输入不长期保留。
- 截屏处理后删除。
- 共同作品和用户附件由引用决定。
- 模型权重支持卸载与重下。

不能通过删除 SQLite 行来假装释放对象文件空间。

## 13. API

```text
estimate_growth(window)
get_storage_breakdown()
evaluate_retention(now)
preview_expiry(policy)
expire_records(batch)
compact_derived(scope)
create_archive(time_range)
mount_archive(archive_id)
verify_archive(archive_id)
rebuild_indexes(scope)
```

## 14. 首版

- 分类容量统计。
- RetentionPolicy。
- 派生节点幂等键和日预算。
- trace 有限保留。
- cache TTL/LRU。
- 删除影响预览。
- 一年/五年合成负载测试。

年度冷分片在实际阈值触发前只设计格式和测试 reader。

## 15. 验收

- 五年模拟不会产生指数级 reflection/link 增长。
- 当前状态查询不因大量冷历史明显退化。
- 删除源 Evidence 后派生内容和索引最终归零。
- TTS cache 清理不影响保存的用户语音。
- 冷档案可验证、挂载并按时间检索。
- 容量不足时停止新大对象写入，而不是产生缺失引用。

## 16. 一手资料

- [SQLite Limits](https://sqlite.org/limits.html)
- [SQLite WAL](https://sqlite.org/wal.html)
- [SQLite PRAGMA optimize](https://sqlite.org/pragma.html#pragma_optimize)
- [SQLite Backup API](https://sqlite.org/backup.html)
- [SQLite VACUUM](https://sqlite.org/lang_vacuum.html)
