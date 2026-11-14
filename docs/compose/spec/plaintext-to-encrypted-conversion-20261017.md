---
feature: plaintext-to-encrypted-conversion-primitive
status: new capability (library primitive); 6 tests; NOT wired to boot
updated: 2026-10-17
baseline: 未提交工作树
---

# §11.6 缺的那块：明文库 → 加密库的转换原语

## 1. 缺口是什么

前几轮（§6.157）做的是**让用户看得见**"保险库已解锁、数据库却是明文"。
**转换本身一直不存在**：`engine` 在 `app.py:216` 建好、vault 在 `:287` 才构造，
`create_engine` 问钥匙那一刻钥匙还没有，**事后也没有任何东西重新加密已有库**。
§11.6 第 60 行早把「普通 SQLite 与备份库仍明文」记成已知缺口。

本轮补上**那块缺失的能力本身**，但**刻意不接进启动流程**——理由见第 4 节。

## 2. 先量：这台机器上转换到底能不能成

上一轮我说过"`sqlcipher_export` 可行"是**引用第 23 轮的旧结论**。本轮**重新实测**，
而且**第一次写错了**：探针里先写了一段半成品 `src.backup(dst)`，
把**明文副本**写进了目标文件，于是打印出 `after export: PLAINTEXT`——
**那是我自己的 bug，不是转换失败**；方向也搞反了（`sqlcipher_export` 要**从明文源
导出到已挂载的加密目标**）。清掉重写后：

```text
plain source : PLAINTEXT  12288 bytes
target       : CIPHERTEXT b'\xd8\x9c\x9d\xe6\x0f&'  12288 bytes
with correct key : 3 rows [('t1','remember-the-cat'), ('t2','第二个想法'), ('t3','third')]
with wrong key   : refused (DatabaseError) -- fail-closed
as plaintext     : refused (DatabaseError) -- good
CONVERSION_WORKS
```

**三条互相独立的证据**：内容（含中文）逐行保留、错钥匙被拒、**当明文读也被拒**。
第三条最容易被漏掉——一个文件可以"拒绝错钥匙"却仍然能被任何明文客户端读，
那样转换就是**表面功夫**。

## 3. 加了什么

`core/src/sora/store/sqlcipher_driver.py` 新增两个原语：

- `convert_plaintext_to_encrypted(source, dest, key)`：
  用 `sqlcipher_export` **写一份加密副本**。
- `plaintext_conversion_is_readable(dest, key, table)`：
  **用钥匙把行读回来**——"头部变了"不是转换的证据，**行还在**才是。

**三条拒绝规则**（都是实测踩过的坑，不是假想）：

| 规则 | 为什么 |
|---|---|
| 目标已存在 → `FileExistsError` | 导出是**追加**进已挂载文件，复用目标会把两个库**搅在一起** |
| 源不是明文（已加密/非库）→ `ValueError` | 导出加密文件需要**它自己的钥匙**，本函数不接收；不拒绝就会把密文页当明文读出，写出一份"看起来转换了"的垃圾 |
| 驱动缺失 → `RuntimeError` | 不假装能力存在 |

**源文件逐字节不变**——这是它可以安全尝试的前提。

## 4. 为什么**不**接进启动流程

第 23 轮实测过：**把保险库挪到 `create_engine` 之前**，
已有明文库会以 `file is not a database` 失败——**naive 修法把能用的安装变成开不了机**，
正撞 §11.6 红线「错误密钥不创建空库覆盖旧库」。

所以本轮**只提供原语，不做"启动时自动转换"**。真正的接线需要一个
**可验证 + 可回滚**的流程，而 `backup.py:378-427` 已经把那个形状写好了：
建 tmp → 归档现场做 rollback pack → 清掉陈旧 WAL/SHM → **原子 replace**。
**下一步应该复用那个形状，而不是在启动路径里就地改文件。**

## 5. 验证：变异 4/4 全杀

```
MUT1 导出方向搞反（导出到 main 而不是目标）
     -> killed by 5 项（内容/加密源拒绝/钥匙门/可读性对照/源不变）
MUT2 去掉"目标已存在"守卫        -> killed by test_it_refuses_to_overwrite_an_existing_target
MUT3 去掉"源已加密"守卫          -> killed by test_it_refuses_a_source_that_is_already_encrypted
MUT4 可读性探针恒返回 True       -> killed by test_the_readability_probe_distinguishes_good_from_bad
restored: True
```

**MUT4 是负对照**：`plaintext_conversion_is_readable` 若恒为 True，
就会给一份坏转换盖章，所以测试要求它对**错钥匙**和**未转换的明文文件**都返回 False。

6 项测试（`tests/test_plaintext_to_encrypted_conversion.py`）：
逐行保留（含非 ASCII）；**双重加密门**（错钥匙拒绝 **且** 明文读也拒绝）；
源文件逐字节不变；拒绝覆盖已有目标；拒绝已加密源；**可读性探针的正负对照**。

`sqlcipher3` 是可选 extra，缺失时**整组 skip 并写明理由**，不假装通过。

## 6. 补测：WAL、自包含性、真实规模、中断（同日）

上一版第 6 节把三件事写成"未做"。本轮**逐条量掉**，而且**第一条推翻了我原来的担心**。

### 6.1 WAL：我担心的数据丢失不成立，但真正的风险在别处

原担心：WAL 模式下最近提交的行还在 `state.db-wal` 里，
导出会不会漏掉？**实测：不会。** 而且**最坏那个场景也不丢**——
**保持一个活的写连接不关闭**（WAL 完全未 checkpoint）直接转换：

```text
live connection kept open; -wal = 32992 bytes
rows visible through the live connection: 300
rows in the converted file: 300
```

**但探测过程暴露了真正该记的事**：把**主库文件单独复制**一份再读：

```text
rows in main-only copy: <error: no such table: thoughts>
```

**整个 schema 都还在 WAL 里**，主库文件当时**什么都没携带**。
所以"**调用方是否已经 checkpoint**"是这份原语**依赖但没写明的隐藏前提**——
它能工作是因为它**打开的是连接**（SQLite 自动合并 WAL），
**而不是复制文件**。这条区别必须固定，否则将来谁把实现改成"复制主库再导出"就会**静默丢数据**。

### 6.2 自包含：转换产物不需要 sidecar

推广时只会替换主库文件，所以产物必须**自己就是完整的**：

```text
enc.db-wal: absent
enc.db-shm: absent
rows WITH sidecars    : 300
rows WITHOUT sidecars : 300
SELF-CONTAINED
```

**没有生成 sidecar，主库文件单独就是完整的**——与 `backup.py` 在 replace 前清
`-wal`/`-shm` 的推理一致。

### 6.3 真实规模（性能约定要求 ≥50000 行）

```text
source rows        : thoughts=50000, evidence=5000
source size        : 6.6 MiB
target size        : 6.7 MiB
converted thoughts : 50000  (expected 50000)
converted evidence : 5000   (expected 5000)
spot check t49999  : ok
SCALE_OK
```

**不只数行数，还抽查了内容**（`t49999` 的正文前缀）——行数可以对上而内容已经坏掉。

### 6.4 中断：半成品会被可读性探针拒绝

```text
partial target size : 4096 bytes
partial readable    : False
INTERRUPTION_DETECTABLE
```

**截断的产物读不出来**，所以推广方**可以拒绝它**，而不是把坏库换上去。
（注意：**这只保证"能被识别"**，不保证"会被自动清掉"——见第 7 节。）

### 6.5 新增 3 项测试，并验证它们有牙

- `test_conversion_reads_through_an_uncheckpointed_wal`：
  **保持活连接不关闭**（因此 WAL 未 checkpoint）转换，要求 120 行全在。
- `test_the_converted_file_needs_no_sidecars`：**删掉 sidecar 后**仍能读出 200 行。
- `test_a_truncated_target_is_rejected_by_the_readability_proof`：截断到 4096 字节必须判 False。

**变异验证（关键）**：把实现改成"**复制主库文件再导出**"（即忽略 WAL 的那个错误实现），
**正是 `test_conversion_reads_through_an_uncheckpointed_wal` 把它杀掉**——
证明这项测试确实守着那条隐藏前提，而不是恰好通过。
另一变异（把可读性探针放宽成"只要头部不是明文就算成功"）
被**截断测试 + 正负对照**两项同时杀掉。

## 7. 未做与边界（重要）

- **没有接进启动流程**，也**没有做"一键转换"的 IPC/UI 入口**：
  转换已有库需要可回滚的推广流程（见第 4 节），**本轮只到原语为止**。
- **「能被识别」≠「会被清掉」**：本轮证明了半成品**读不出来**，
  但**没有写"推广前必须删除残留 `dest`"的逻辑或测试**——
  真正接线时这是个必须补的守卫。
- **没有跨机/跨用户恢复验证**：§11.6 验收要求"在另一个 Windows 用户/设备恢复加密库"，
  需第二台机器，**未做**。
- **规模测试是 6.6 MiB / 55k 行**，不是生产库那样的量级；
  **没有测超大库（如 GiB 级）的内存占用与失败中间态**。
- 前几轮开放项不变：`SORA_DB_KEY` 与 vault **优先级**、`public_export` 未接线、
  `keep_days` 未接 IPC、真 QQ 凭据验收未做、Windows Hello 未做。
