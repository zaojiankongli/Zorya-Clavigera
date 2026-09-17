---
feature: asset-storage-architecture
status: detailed-design
updated: 2026-09-16
---

# 本地资产与对象存储架构 v1

## 1. 决策

基础安装不运行 MinIO，也不把所有二进制内容塞入 SQLite。

```text
SQLite
  结构化事实、认知状态、消息、关系、任务、资产元数据

LocalObjectStore
  用户音频、图片、附件、共同作品、音色样本和导出产物

ResourceStore
  应用随包资源、Live2D 模型、可选本地模型权重

CacheStore
  可重建 TTS 音频、缩略图、临时截图和下载分片

S3ObjectStore（可选）
  MinIO / NAS gateway / 云对象存储 / 自托管远端
```

SQLite 是关系和事实的权威；对象存储只保存字节。
任何对象存储都不能成为记忆、关系或角色状态的权威数据库。

## 2. 为什么不把大文件都放 SQLite

SQLite 支持 BLOB，但“能存”不等于适合所有文件。
官方测试给出的经验规则是：小于约 100 KB 的 BLOB 可能在数据库内更快，
大于约 100 KB 时独立文件读取通常更快；具体阈值仍需在目标机器验证。

因此初始策略：

- 很小且必须与事务完全一致的数据可放 SQLite，例如小型结构化快照或图标。
- 对话文本、JSON、向量缓存和索引元数据放 SQLite。
- 音频、图片、文档、模型、共同项目产物和超过配置阈值的 BLOB 放对象仓。
- 阈值是可测参数，不作为无法调整的业务规则。

SQLite 自身的 BLOB/row 上限不是本产品选择外部对象仓的主要理由。
主要理由是备份粒度、流式读写、去重、缓存策略、更新和资源生命周期。

## 3. 为什么默认不使用 MinIO

MinIO/AIStor 是一个独立对象存储服务，带 S3 API、身份权限、TLS、版本、
生命周期、复制、监控和服务运维。对单用户本机桌面产品，它会增加：

- 额外常驻进程、端口和启动恢复逻辑。
- 凭据、证书、升级和数据目录管理。
- 安装体积、日志、健康检查和故障模式。
- 产品/开源版本及许可选择。
- SQLite 与对象服务之间的双系统一致性问题。

这些成本不能改善单机上的核心记忆质量。

MinIO 适合以下条件出现后作为可选 adapter：

- 多设备需要通过网络访问同一批对象。
- Core 迁移为多实例或远端服务。
- 用户已经有自托管 S3/MinIO。
- 需要对象版本、远端生命周期、复制或独立备份服务。
- 团队/多用户产品需要共享大型资源。

仅仅因为本地模型或音频很大，不需要 MinIO；普通文件系统更直接。

## 4. 本地内容寻址仓

默认目录：

```text
%LOCALAPPDATA%\Sora\
  data\state.db
  objects\
    sha256\ab\abcdef...
  resources\
    packs\<pack-id>\<version>\
  cache\
    tts\
    thumbnails\
    downloads\
  staging\
  backups\
```

对象键使用内容哈希：

```text
sha256:<hex>
```

优点：

- 相同内容自动去重。
- 写入后可校验损坏。
- 数据库只保存稳定 object key，不依赖用户原始文件名。
- 备份和迁移可以按 manifest 校验。

原始文件名、展示名、MIME、来源和所属项目放 SQLite，不编码进对象路径。

## 5. 资产元数据

`assets`：

```text
asset_id
object_key
storage_profile
media_type
byte_size
content_hash
created_at
source_kind
source_ref
sensitivity
encryption_state
retention_policy
status
```

`asset_references`：

```text
asset_id
owner_type       message / evidence / project / voice_profile / diary / export
owner_id
purpose
created_at
deleted_at
```

`asset_variants`：

```text
source_asset_id
variant_asset_id
variant_type     thumbnail / transcoded / normalized / waveform
generator_version
```

`object_operations`：

```text
operation_id
object_key
operation_type
state            staged / object_committed / metadata_committed / failed
attempt
last_error
```

不能只用 `ref_count` 判断删除；引用表才是事实，ref count 只是可重建缓存。

## 6. 写入协议

本地文件系统与 SQLite 不能共享真正的 ACID 事务，因此使用可恢复状态机：

1. 流式写入 `staging/<operation-id>.tmp`，同时计算哈希和大小。
2. 校验类型、大小和可选安全规则。
3. 写入 `object_operations = staged`。
4. 原子 rename 到内容寻址路径；同哈希已存在则复用。
5. 标记 `object_committed`。
6. 在 SQLite 事务中写 asset 和 owner reference。
7. 标记 `metadata_committed`。

崩溃恢复：

- staging 有文件、无操作记录：过期后清理。
- object 已存在、元数据未提交：根据 operation 重试元数据提交。
- 元数据引用对象缺失：标记损坏并从备份/远端恢复，不静默返回空内容。
- 孤立对象：超过保护期且无引用后垃圾回收。

## 7. 删除协议

1. 在 SQLite 事务中撤销 owner reference，并写 deletion intent。
2. 立即让应用层不再访问该资产。
3. 如果仍有其他引用，保留对象。
4. 无引用且超过撤销保护期后删除本地对象。
5. 远端后端异步确认删除；未确认时显示待同步。
6. 删除派生 variant、缩略图、波形和长期缓存。

敏感资产可以配置跳过撤销保护期。删除用户音色样本时，
还需要执行 provider 支持的远端删除；本地删除不等于云端已删除。

## 8. 不同数据的存放

| 数据 | 存放位置 | 说明 |
|---|---|---|
| 对话与记忆结构 | SQLite | 可查询、版本化、事务一致 |
| 小型结构化 BLOB | SQLite | 仅经测量后使用 |
| embedding float32 | SQLite cache 或独立索引 DB | 可重建，不进对象仓 |
| TTS 临时音频 | CacheStore | 默认短期，不自动成为长期记忆 |
| 用户保存的语音 | LocalObjectStore | 有 asset 引用和保留策略 |
| 音色克隆样本 | LocalObjectStore 加敏感标记 | 不进入普通索引和日志 |
| 截屏 | staging/cache | 默认处理后删除，除非用户明确保存 |
| 共同作品/附件 | LocalObjectStore | 版本、作者和意义保存在 SQLite |
| Live2D 模型 | ResourceStore | 资源包 manifest、版本和许可 |
| ASR/TTS/embedding 权重 | ResourceStore | 独立安装包和兼容性 manifest |
| 日志 | logs | 单独轮转，不进入对象仓 |

## 9. ObjectStore 端口

```text
put(stream, metadata, expected_hash?) -> ObjectRef
open(object_ref, byte_range?) -> stream
head(object_ref) -> ObjectInfo
exists(object_ref) -> bool
delete(object_ref) -> DeleteResult
copy(source, target_profile) -> ObjectRef
verify(object_ref) -> VerificationResult
health() -> ProviderHealth
```

`ObjectRef`：

```text
profile_id
object_key
content_hash
byte_size
media_type
```

业务层不接触本地绝对路径、bucket 名或 S3 URL。
需要给 UI 播放时由 Core 提供短期本地读取能力，不把永久路径作为协议。

初始实现：

- `LocalObjectStore`
- `DisabledRemoteObjectStore`

后续：

- `S3ObjectStore`，兼容 MinIO 或云端 S3 API。
- `MirrorObjectStore`，本地优先、后台上传。

## 10. 远端对象存储策略

启用远端并不意味着把本地数据全部上传。
每种资产按策略选择：

```text
local_only
remote_backup
remote_primary_with_cache
sync_selected
```

角色记忆默认 `local_only`；用户明确选择同步后才把相关对象加入上传队列。
SQLite 中保存同步状态、目标 profile、远端版本、ETag/校验值和错误。

多设备同步还需要数据库事件同步、冲突解决、设备身份和端到端加密设计。
对象上传成功本身不能实现“早空在多台设备上是同一个人”。

## 11. 备份

一个完整备份包含：

```text
state.db consistent snapshot
object manifest
referenced objects
resource pack references
schema version
application version
encryption metadata
deletion tombstones
```

缓存和可下载模型权重默认不进入备份。
恢复先校验 manifest，再开放数据库写入；缺失对象明确标记。
不能只复制 `state.db` 就声称完成完整备份。

## 12. 容量与维护

- 设置页显示 SQLite、对象、资源、缓存、日志分别占用。
- CacheStore 有独立上限和 LRU/TTL。
- LocalObjectStore 不因“长时间未访问”自动删除仍被引用的资产。
- 大模型资源可以卸载后按 manifest 重下。
- 提供对象完整性扫描、孤儿扫描和引用重建。
- 磁盘不足时停止新对象写入，不能让 SQLite 记录一个并不存在的成功资产。

## 13. 首版范围

M0-M2 实现：

1. `LocalObjectStore` 与内容哈希。
2. assets/references/operations 表。
3. staging、原子提交、恢复和垃圾回收。
4. TTS cache、共同作品和用户附件三类资产。
5. 完整备份 manifest。
6. `S3ObjectStore` 接口与 fake，不安装 MinIO。

MinIO/S3 实际联调作为扩展轨道，只有出现远端备份或多设备需求才进入主线。

## 14. 一手资料

- [SQLite Internal Versus External BLOBs](https://sqlite.org/intern-v-extern-blob.html)
- [SQLite Implementation Limits](https://sqlite.org/limits.html)
- [MinIO AIStor Documentation](https://docs.min.io/aistor/)
- [MinIO Open Source Repository](https://github.com/minio/minio)

