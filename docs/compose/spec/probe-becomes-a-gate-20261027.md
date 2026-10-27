---
feature: 一个只会打印、永远不会失败的取证脚本；以及一个没做成的验证
status: done（含一段未完成的尝试，已回退并如实记录）
updated: 2026-10-27
---

# P-297 U9 取证脚本进门前，先把「永远不会失败」修掉

## 1. 从哪来

P-296 把差集从 9 个缩到 8 个。这一片继续挑，里面最像「证据脚本」的是
`probe_key_source_conflict.py`——U9（两把数据库钥匙）的取证脚本。

## 2. 第一件：它永远不会失败

读它的结尾：

```
print(f"KEY_SOURCE_CONFLICT_MEASURED {findings}")
return 0
```

**`return 0` 是无条件的。** 无论量到什么——优先级反了、错钥匙开得了库、拒绝变成
traceback——它都打印一份 JSON 然后成功退出。

这正是它该被 P-296 那种门拦下的原因：**一个只会打印的脚本不是门**。
它当初的用途是「取证」，取证脚本的职责是产出读数，不是断言；但一旦它要进门，
就必须先知道自己该断言什么。

## 3. 该断言什么：从它的读数里找

先真跑一次，拿到实际值：

```
KEY_SOURCE_CONFLICT_MEASURED {
  'db_header': 'ENCRYPTED',
  'vault_wins_over_env': True,          <- 优先级（U9 工程半的决定）
  'boot_ready_with_wrong_key': False,   <- 错钥匙必须开不了库
  'operator_output_has_readable_sentence': True,   <- 拒绝必须可读
  'operator_output_has_traceback': False,          <- 且不能是栈帧
  'operator_output_lines': 4,
}
```

这四项**都是本仓库做过的决定**，每一条都可能悄悄回退。于是把它们写成五条判据
（多一条 `lines == 0`，防止「什么都没输出」被当成「没有栈帧」）。

## 4. 负对照（这一步不能省）

把 `_db_key()` 的优先级反过来（env 赢过 vault）：

```
vault_wins_over_env: False
  FAIL the vault key no longer wins over SORA_DB_KEY
KEY_SOURCE_CONFLICT_REGRESSED
exit=1
```

**精确点名，退出码 1。** 注意同一轮里 `operator_output_has_readable_sentence` 仍是
`True`——说明这几条判据是**各自独立**的，不是一根绳上的。

拔掉后 `KEY_SOURCE_CONFLICT_OK`，`git status core/src` 为空（零残留）。

## 5. 进门

`PerformanceSpec(id="key-source-conflict", component="startup", gates=True,
long_running=False, timeout_s=300)`，**5.9s**，进 `--quick`。

```
$ uv run python scripts/perf_all.py --only key-source-conflict
[  ok  ] probe_key_source_conflict.py vault key beats SORA_DB_KEY, a wrong key cannot
         boot, and the refusal is readable  (5.6s)
PERF_ALL_OK
```

`test_performance_catalog.py`：40→**41** 成员，18 passed。

## 6. 一段**没做成**的尝试（如实记录）

`privacy-vault-conversion-design-20261019.md` §6.2 有一条明确的设计承诺：

> `core/scripts/verify_staged_conversion_boot.py`：增加"隐私库 + 密码"的**第 4 次启动**。

这一条**从来没落地**：脚本里没有任何 `privacy` 字样。而它守的东西是实的产品问题——
**隐私库用户解锁之后，之前暂存的转换到底会不会真的落下**。矩阵只证明了「等待解锁」，
没证明「解锁之后」。

我尝试实现它，**没做成**：加了一个函数驱动真实 WS 契约（`--port 0`、从
`SORA_CORE_READY` 读 port/token、按 `reply_to` 关联），但握手**始终 403**。
试过三种解析方式（正则、收紧正则、照 `verify_converted_db_serves.py` 的
`split("port=")`），也把解释器从 venv 路径换成 `sys.executable`，都还是 403。

**我没有继续猜。** 回退了这个改动（`git checkout`），确认脚本恢复 `BOOT_CONVERSION_OK`。

### 这个「没做成」本身就是这一片的结论之一

- **设计承诺未落地**：那条第 4 次启动仍然不存在；
- **缺口是真的**：它守的是「解锁后转换是否生效」，不是修辞；
- **我的失败点**：403 说明鉴权没通过，而我没定位到原因——可能是 Core 在 sealed 状态下
  的鉴权路径与 `verify_converted_db_serves.py` 的场景不同（后者是已解锁的库），
  这一点**我没有验证**。

## 7. 边界

- **差集还剩 7 个**（本片只处理 1 个）。
- **`probe_conversion_rollback_archive.py` / `probe_sealed_window.py` /
  `probe_sqlite_encryption.py` 仍是纯取证脚本**：它们要不要进门，取决于「它们量的东西
  是否已有判据」——本片只证明了 `probe_key_source_conflict` 有，其余**没逐个判断**。
- **`privacy_restore_drill.py` / `upgrade_drill.py` 未判断**：它们依赖备份/升级路径，
  成本更高，需要单独量。
- **`verify_asr_provider.py` 属外部条件**：需要真实 ASR Provider。
- **`verify_tree.py` 本身是入口**，不需要注册（它调用其他成员）。