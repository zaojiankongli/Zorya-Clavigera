---
feature: privacy-vault
status: detailed-design
updated: 2026-09-16
---

# 本地隐私保险库、加密与数据控制 v1

## 1. 目标与威胁模型

早空会保存长期对话、关系、声音、截图、作品和认知推断。
“数据在本机”不等于“数据安全”。

需要防护：

- 设备丢失、磁盘或备份被复制。
- 其他普通 Windows 用户读取文件。
- 明文临时文件、日志和崩溃转储泄露。
- 应用锁定后继续被 UI、后台任务或音频访问。
- 删除后由派生索引、缓存和旧运行附件重新出现。

不承诺抵御：

- Vault 已解锁时同一用户权限下的恶意进程。
- 管理员、内核、调试器或被攻陷的系统。
- 键盘、屏幕和音频窃取软件。
- 用户主动发送给云 Provider 后的服务端风险。

## 2. 两种本地模式

### Convenience Mode

- 随机 Vault Master Key 由 Windows DPAPI current-user 包装。
- 用户登录当前 Windows 账户后，Core 可以自动解锁。
- 适合托盘常驻和自主生活。
- 明确说明：同一用户上下文中的恶意进程仍是威胁。

### Privacy Lock Mode

- Master Key 同时由隐私密码派生的 Key Encryption Key 包装。
- 启动、空闲超时、Windows 锁屏、睡眠或用户手动锁定后需重新解锁。
- 后续可接 Windows Hello 作为二次解锁方式。

模式可切换；切换只重包 Master Key，不重新加密所有对象。

## 3. Key Hierarchy

```text
User Credential / DPAPI
        |
        v
Vault Master Key (VMK)
        |
        +-- Database DEK
        +-- Object DEK per object or object group
        +-- Backup DEK per backup
        +-- Export DEK when encrypted export is requested
```

规则：

- VMK 和 DEK 均随机生成。
- 配置文件只存 wrapped key、版本和 KDF 参数，不存明文。
- 不使用 machine-wide DPAPI。
- 每个加密对象绑定 object key、版本、MIME 等元数据作为认证附加数据。
- 算法使用成熟库提供的认证加密，不自研密码算法。
- M0 通过探针选择 AES-GCM 或 XChaCha20-Poly1305 实现。

## 4. VaultState

```text
sealed
-> unlocking
-> unlocked
-> locking
-> sealed

error_recovery
```

锁定流程：

1. 停止新 cycle、主动和外部工具。
2. 取消生成、TTS 和模型 worker。
3. 完成或回滚短数据库事务。
4. checkpoint WAL，关闭 DB 与对象句柄。
5. 清空 UI 快照、工作记忆和音频缓冲。
6. 尽力清除进程内密钥。
7. 进入 sealed。

解锁后从 committed state 重建工作上下文，不能恢复锁定前的未发送草稿。

### 4.1 Sealed Mode 能力

Privacy Lock 不能在“偷偷访问敏感数据”和“静默错过所有承诺”之间二选一。
用户可以选择是否启用最小化 sealed schedule envelope：

```text
schedule_id
fire_at
coarse_kind
requires_unlock
expires_at
```

sealed mode：

- 禁止打开数据库、对象仓、记忆、关系、模型和工具。
- 禁止生成主动内容或访问提醒正文。
- 可以由不含敏感正文的最小 envelope 唤醒通用通知：
  “早空有一件需要解锁后处理的事”。
- 默认不展示事件标题、人物、项目或消息内容。
- 用户可彻底关闭 sealed envelope；此时锁定期间不触发任何提醒。

解锁后执行 `missed_intent_reconciliation`：

- 标记哪些事项因锁定未执行。
- 重新检查时效和打扰条件。
- 合并、过期或询问用户。
- 不假装曾准时提醒或完成。

## 5. SQLite 加密

要求是经过验证的页级认证加密，而不是只加密几个文本字段。
SQLCipher 是候选实现，不在探针前锁死发行方式。

M0 验证：

- Windows x64 打包和许可证路线。
- `aiosqlite`/SQLAlchemy 连接初始化。
- key 必须是连接后的首批操作，并实际读取验证。
- WAL、FTS5、backup、migration、错误密钥和崩溃恢复。
- `rekey` 与加密导出。

额外敏感字段可以用独立 DEK 加密，但不能用字段加密代替整个数据库保护。

## 6. 对象、缓存和临时文件

- LocalObjectStore 对敏感对象分块认证加密。
- staging 从第一字节开始加密，不把明文写入系统 `%TEMP%`。
- TTS 临时音频默认只在内存或加密 cache。
- 截图默认短期加密，处理后删除。
- 音色克隆样本使用独立 DEK 与更严格 retention。
- 缩略图、波形、转码和 embedding 等派生内容继承源数据敏感等级。
- 资源包和公开模型权重可只做哈希校验，不强制加密。

## 7. 日志与诊断

默认日志只包含：

- operation/cycle/event ID。
- 时间、模块、状态和错误类别。
- 大小、延迟和 provider 名。

禁止默认写入：

- 完整对话。
- Prompt、记忆内容和工具参数正文。
- API Key。
- 屏幕和音频内容。

日志默认短期轮转。崩溃转储默认关闭；
诊断模式由用户确认、限定时长，并说明转储可能包含进程明文。

## 8. 备份与恢复

每个备份使用独立 DEK，manifest 包含：

```text
backup_id
created_at
schema_version
application_version
database_hash
object_manifest
key_version
deletion_tombstone_watermark
```

提供：

- DPAPI 绑定的本机恢复。
- 用户保存的离线恢复包/恢复密钥。
- 可选密码加密的跨机器恢复。

发布前必须完成恢复演练。没有恢复方式时明确提示：
重装系统或丢失 Windows 用户凭据可能导致数据不可恢复。

## 9. 密钥轮换

```text
key_version
wrapped_vmk_versions
dek_version
rotation_state
```

- 常规 VMK 轮换优先重包 DEK。
- Database DEK 轮换放维护窗口。
- 对象 DEK 可以按访问或后台预算渐进重加密。
- 轮换中保留恢复 journal，不能出现一半新钥匙、一半旧钥匙且无记录。

## 10. 删除

删除分层：

```text
hide/suppress
active-data delete
cryptographic delete
backup expiry
remote deletion confirmed
```

- 活动数据删除立即使上下文和检索失效。
- 对象删除独立 DEK，可以通过销毁 DEK完成密码学删除。
- SQLite 普通删除不保证旧页立即清除；配置和维护时验证 secure delete/VACUUM。
- FTS、WAL、临时表、派生索引、SDK 附件和缓存单独处理。
- 备份保留墓碑，直到相关备份过期或重写。
- UI 显示“本机活动数据已删除 / 备份待过期 / 远端待确认”。

## 11. Provider 数据边界

每个 Provider profile 声明：

```text
data_categories
minimum_context
retention_claim
region?
user_confirmation
```

Cloud 请求只取当前动作所需最小数据。Vault 解锁不表示允许把全部记忆发给 Provider。

## 12. API

```text
initialize_vault(mode)
unlock(credential)
lock(reason)
wrap_key/unwrap_key
open_database()
encrypt_object/decrypt_object_stream
create_backup(target, policy)
restore_backup(source, credential)
rotate_keys(scope)
delete_data(target, mode)
get_vault_status()
```

## 13. 首版必须完成

- DPAPI current-user VMK 包装。
- Convenience/Privacy Lock 两种模式。
- VaultState 与锁屏/睡眠处理。
- 加密 SQLite 候选实测并选型。
- 加密对象、staging 和备份。
- 日志正文禁止规则。
- 恢复包与恢复演练。
- 删除状态可见。

## 14. 后置

- Windows Hello 解锁。
- S3/MinIO 客户端侧加密。
- 跨设备密钥共享。
- 硬件安全模块。
- 在线无停机全库换密钥。

## 15. 验收

- 锁定后 UI、WS、后台任务和音频都无法读取敏感数据。
- 复制 `state.db`、objects 或 backup 到另一用户环境无法读取。
- 错误密钥不会创建空数据库覆盖旧数据。
- 临时目录中没有明文截图、音频和导出文件。
- 删除后 FTS、向量、缓存和旧运行附件不再返回内容。
- 恢复演练能在干净 Windows 用户环境重建完整数据。

## 16. 一手资料

- [Windows DPAPI CryptProtectData](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)
- [Windows BitLocker](https://learn.microsoft.com/en-us/windows/security/operating-system-security/data-protection/bitlocker/)
- [SQLCipher API](https://www.zetetic.net/sqlcipher/sqlcipher-api/)
- [SQLite PRAGMA secure_delete](https://sqlite.org/pragma.html#pragma_secure_delete)
- [SQLite VACUUM](https://sqlite.org/lang_vacuum.html)
