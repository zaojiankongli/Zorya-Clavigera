---
feature: privacy-vault-encryption
status: defect confirmed, not fixed; naive fix measured to brick the install (§4.1, §8)
updated: 2026-10-17
baseline: 未提交工作树
---

# 设了密码的隐私库，磁盘上还是明文

## 1. 起因：不是搜查，是**跑**出来的

§11.6 一直挂着一条开放项（`backup-encrypted-db-20261017.md` §6）：

> **真机 privacy vault 端到端（用户设密码→备份→恢复）仍需人工走一遍。**

这条不需要第二台机器，所以本轮把它真的走了一遍：真 Core 进程、真 WS、
真 privacy 库、**两次真重启**。写成了可复跑的
`core/scripts/privacy_restore_drill.py`（按 `upgrade_drill.py` 的惯例，
JSON 报告 + `PRIVACY_RESTORE_DRILL_OK/FAIL`）。

**跑出来的是别的东西。**

## 2. 结论先说

**privacy 模式的保险库不会加密数据库。**实测 `state.db` 的文件头是
`SQLite format 3`（明文），而且在**四次连续启动**里都是明文——
每次都成功解锁了密码。

| 启动 | 操作 | `state.db` 文件头 |
|---|---|---|
| #1 | `onboarding.set_vault(mode=privacy)` | **PLAINTEXT** |
| #2 | 重启，解锁 | **PLAINTEXT** |
| #3 | 重启，解锁 | **PLAINTEXT** |
| #4 | 重启，解锁 | **PLAINTEXT** |
| 对照 | 只设 `SORA_DB_KEY`（不建库） | **ENCRYPTED** |

对照那一行是关键：**加密功能本身是好的**。所以问题不在 SQLCipher 接线，
而在"钥匙根本没有在需要它的那一刻被交出来"。

因此一个"sealed"（已封存）的 privacy 库，`state.db` 仍然**可读**：

```text
boot2 (vault sealed): state=sealed, 2 rows, db=PLAINTEXT
   content: ['记住：我的猫叫豆豆']
```

`vault.status` 说 `sealed`，历史却一字不差读得出来。§11.6 的验收写的是
「privacy **必须密码 KEK 解锁**」——这条目前不成立。

## 3. 根因：开机顺序

`core/src/sora/app.py`：

| 行 | 代码 | 效果 |
|---|---|---|
| **214** | `engine = await create_engine(paths.db_path)` | **在这一行取一次 `_db_key()` 并开连接** |
| 269 | `vault = Vault(paths.vault_path)` | 保险库对象**此刻才被构造** |
| 273–274 | `VaultService(vault)` / `startup_unlock()` | 解锁（privacy 保持 sealed） |

`create_engine`（`store/db.py:325`）里 `key = _db_key()` **只在建引擎时读一次**。
而引擎在 **214 行**就建好了，保险库到 **269 行**才存在。
**页面密钥永远不可能在它被问的那一刻存在。**

这条链条有三个环节，各自都对，合起来错：

```text
lines 214 vs 269/273  →  create_engine 采样密钥时，vault 还没构造
store/db.py:325       →  密钥只采样一次，此后不再重取
application/onboarding.py:153  →  set_vault 建库时，引擎早已明文开好，也不重开
```

## 4. 实测更正：读数把上文的推断收窄了（2026-10-17 第二轮）

上文 §3 的链路是对的，但"**开机顺序**"这个说法**只在 convenience 模式下成立**。
把三种情况都量了一遍（不是推断）：

| 情况 | 引擎先开（今天） | 保险库先开（假设的顺序修复） |
|---|---|---|
| **convenience**（DPAPI 开机自动解锁） | PLAINTEXT | **ENCRYPTED** ✅ |
| **privacy**（设计上开机 sealed） | PLAINTEXT | **PLAINTEXT** ❌ |

**privacy 模式加"把保险库挪到引擎前面"也不解决**：privacy 库按设计开机就是
sealed，所以 `create_engine` 采样时**依然没有密钥**。顺序只是
convenience 那半边的原因。

### 4.1 更要紧的：天真的修法会把用户装不上去

既然 privacy 要等用户输入密码，直觉的修法是"让密钥在需要时可用"。
**实测这个修法会把一个能用的安装变成开不了机**：

```text
setup: db=PLAINTEXT + privacy vault created   （=今天设了密码的真实用户）
A. 按今天的代码启动        : OK   — 起来了，历史可读
B. 把密钥供上（=天真修法） : FAILED — sqlcipher3.dbapi2.DatabaseError:
                                      file is not a database
```

原因是 SQLCipher 打开一个**明文**文件会**硬失败**
（`hmac check failed for pgno=1`）：那个文件不是"没加密的同一个库"，
在加密通道眼里它是**坏文件**。所以"开始要密钥"不是加密，是**让用户的历史打不开**——
正好撞上 §11.6 自己写的红线「错误密钥不创建空库覆盖旧库」。

**因此正确修法必须先"转换"已存在的明文库，而不是改问钥匙的时机。**
这把上一轮"四个产品语义问题"里最有分量的那个变成了**有实测支撑的结论**。

### 4.2 转换本身是可行的（驱动不是瓶颈）

测了转换路径，用锁定的 `sqlcipher3` 0.6.2 wheel：

```text
sqlcipher3 available: True
sqlcipher_export  : OK
  target header   : ENCRYPTED
  readable rows   : [('remember-the-cat',)]
```

`ATTACH ... KEY` + `SELECT sqlcipher_export('encrypted')` 能把明文库转成
加密库，且**用密钥读得回来**。所以**阻塞点不在驱动，在应用层的设计**：
什么时候转（建库时？下次启动？）、中途断电怎么办（半加密是最难恢复的状态）、
转换失败要不要回滚、`-wal` 里已有的明文页怎么办。这些仍是决策，不是编码。

## 5. 我排除的可能：不是 resolver 的锅

第一版假设是「`VaultService.__init__` 在 vault 不存在时就注册了 resolver，
之后没人重新注册」。**实测这条是错的**，如实记下：

```text
  after VaultService() (vault absent)  -> None (plaintext)
  after create_privacy()               -> KEY PRESENT   <-- 会重新求值
```

resolver 是**惰性**的（每次调用现算），`create_privacy()` 之后就能返回密钥。
所以问题不是"resolver 记了旧答案"，而是**连接已经用明文开好了，没人再去开第二次**。

这个区分很重要：它把"改一行 resolver"这种错修法排除掉了。

## 6. 顺带证明的事：延迟恢复逻辑是**对的**

第 15 轮修的"sealed 时不消费 marker"逻辑，我这次也单独验了：
手工构造出它需要的状态（**加密的库 + 拿不到钥匙**），

```text
1. 用 SORA_DB_KEY 造加密库        : db=ENCRYPTED
2. 改数据并暂存恢复               : marker=True
3. 不带 key 启动（加密库打不开）  : marker 仍在 = True   <-- 延迟生效
4. 再带 key 启动                  : ALPHA 回来了、BETA 没了、marker 消费
DEFERRAL_LOGIC_CORRECT_WHEN_PRECONDITIONS_HOLD
```

**代码是对的，缺的是前置条件。**这与第 18 轮的教训互补：
那里是"代码有洞、测试没覆盖"，这里是"代码没洞、产品流程永远走不到它"。

## 7. 这道题原来没被发现的**原因**，值得单独记

本轮最有价值的一步不是跑通了演练，而是**发现我的演练一开始是假的**。

第一版演练跑出 `PRIVACY_DRILL_OK`。我没有就此收工，而是做了变异：
把 `if not sealed:` 改成 `if True:`（**即第 15 轮那个原始 bug**），
重跑——**演练依然是绿的。**

追下去，机制named在这里：

```text
clean: boot2 marker still present = False,  boot2 rows = [已恢复内容]
mut1 : boot2 marker still present = False,  boot2 rows = [已恢复内容]
```

两行一样，说明 **boot2 时恢复就已经成功了**——因为库是明文，不需要钥匙，
`sealed` 从来没成立过。**我的演练在它声称要测的那条路径上根本没有牙齿。**

**"演练全绿"和"演练真的在测东西"是两件事。**修法是让演练**断言自己的前置条件**：
`live_db_is_encrypted`。现在它诚实地报 FAIL，而这正是本片要找的东西。

同一轮里我还在探针上栽了两次（都不算产品缺陷，一并记下以便下一个人不重踩）：

1. **读 WS 的"下一帧"当回复**。Core 会**主动推**帧
   （`conversation.delta`、`conversation.run_state`、`conversation.ack`），
   于是"下一帧"常常是无关推送——读数在每一步都是 `messages: 0`，
   看起来**完全像**"数据没写入数据库"。真正的关联字段是 **`reply_to`**：
   回复带自己的新 `id`，把请求的 id 放在 `reply_to`。
   用 `id` 匹配则永远不中，只会挂到超时。
2. **向 `conversation.history` 要"当前会话"**。它按
   `WHERE conversation_id = :cid` **精确**匹配，空串什么都不匹配。
   壳根本不调它——`useCompanion.ts:530` 走的是 `core.snapshot`。
   要按**真实消费者**的读法回读。

两条都不是产品的问题，但**都会指向"数据库没写进去"这个错误结论**。

## 8. 为什么本轮不修

不是范围问题，是**产品语义问题**。第二轮把第一项从"顾虑"实测成了**硬约束**：

1. **已存在的明文库必须被"转换"，不能只是开始要密钥。**
   §4.1 实测：直接把密钥供上 → `file is not a database` → **开不了机**。
   §4.2 实测：`sqlcipher_export` 可转且可读回，所以**驱动不是瓶颈**。
   真正的决策在于**什么时候转、断电怎么办**：中途失败会留下"半加密"文件，
   那是最难恢复的状态；而 `state.db-wal` 里可能还压着明文页，
   转主库不能漏掉它。对照 `rekey` 之所以便宜，正是因为它**只重包不重写**。
2. **开了隐私模式之后，`state.db` 之外的东西呢？**`state.db-wal`、对象仓、
   `config/provider-env.json`、备份包。**这里第二轮实测出一个比预期更糟的结果**：
   写入一条消息后，明文内容**在 `-wal` 里能找到、在主库 `state.db` 里反而找不到**
   （主库还没 checkpoint）：

   ```text
   state.db      : PLAINTEXT  1019904B, secret_in_bytes=False
   state.db-wal  :  185432B,              secret_in_bytes=True
   ```

   也就是说**用户明文的实时副本此刻就在 WAL 里**。上一轮写的
   "`-wal` 同样含明文页"是对的，但**说轻了**——它不是附带品，
   转换方案必须**先处理 WAL 再谈主库**（否则"主库已加密"会是个假象，历史仍在 `-wal` 里）。
   注意这是**这一轮**的读数（185KB），上一轮记的 177KB 是另一次运行，两者不矛盾。
3. **`SORA_DB_KEY` 与 vault 的关系**。现在环境变量是**显式覆盖**，
   优先级高于金库。上表 B 就是"环境变量压过金库"的形态，
   而它恰好是**最坏的那个结果**（开不了机）。两把钥匙同时存在时谁说了算、
   要不要拒绝启动，属安全策略决定。
4. **先有鸡还是先有蛋**：privacy 库设计上开机保持 sealed，可
   `create_engine` 在解锁之前就跑了。§4 的表证明**单纯调换顺序不够**
   （privacy 那格仍是 PLAINTEXT），所以这里没有"顺手改一行"的选项。

**所以本轮交的仍然是"把这道题变成一道有证据的题"，不是"把它改坏"——
而且是上一轮的加强版：现在我知道天真修法会把用户的安装变成开不了机，
也知道正确的那个修法在驱动层是可行的。**

**口径的后续缩窄（2026-10-28）**：缺口已定位到一次调用——
`OnboardingService.set_vault(mode=privacy)` 从不暂存转换；「暂存 → 重启 → 解锁」
这条链路本身已实测可行（`privacy-encrypt-gap-narrowed-20261028.md`、
`sealed-boot-s2b-conversion-lands-20261019.md`）。本节的产品决策（何时转、
断电窗口、两把钥匙）对那一次调用仍然成立，缺陷状态不变。

## 9. 验证与门禁

- 新增 `core/scripts/privacy_restore_drill.py`：真 Core + 真 WS + 真两次重启，
  JSON 报告 + 退出码。**当前如实报 `PRIVACY_RESTORE_DRILL_FAIL`**，
  失败项为 `live_db_is_encrypted` 与 `restore_deferred_while_sealed`。
- 演练**没有牙齿**这一点是被变异证明的（§7），不是推测；
  修法是断言前置条件，而不是把断言删掉让它变绿。
- **第二轮新增的读数**（§4）全部是实测，不是推断：三种"引擎/保险库顺序"组合、
  "天真修法开不了机"（真进程启动失败）、`sqlcipher_export` 可转且可读回。
- 迁移/备份延迟逻辑另有 11 项既有单测覆盖（`tests/test_backup_encrypted.py`），
  两轮**均未改一行产品代码**，因此全量读数不变。
- 探针全部删除（`core/dist/_*` 已清空）。

## 10. 未做

- **没有修**（§8 的四个语义问题未定；其中第 1 项已是实测的硬约束）。
- 演练只在 **privacy** 模式跑过。§4 的表补测了 convenience 的**顺序**差异
  （vault-first 会加密），但**没有**用真 Core 起停跑 convenience 的端到端；
  那一格是进程内实测，不是真机演练，如实标注。
- 没有测 `state.db-wal`、对象仓、备份包各自的加密状况（§8 第 2 点只提出了问题）。
  **其中 `-wal` 已补测**（§8 第 2 点：明文内容在 `-wal` 而不在主库），
  对象仓与备份包仍未测；上一轮的 177KB 读数未复测（本轮为 185KB，属不同运行）。
- 没有跨设备/另一 Windows 用户恢复演练（仍需第二台机器）。
- Windows Hello 未做。
