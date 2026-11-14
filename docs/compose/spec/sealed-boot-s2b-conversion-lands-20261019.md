---
feature: sealed-boot-s2b-conversion-lands
status: S2b 落地（开关默认关）；隐私库的暂存转换**首次真的写入**（真 Core 端到端 8/8）
updated: 2026-10-19
baseline: HEAD 2ced4c4（S2a）
---

# 隐私库转换 S2b：引擎在解锁之后才建，转换因此真的写入

## 1. 这条遗留有多长寿

从 §6.173 起，十几轮交接里反复写着同一句"**核心缺陷仍未修：隐私库的转换依然永远不落**"。
机制在 `privacy-vault-conversion-design-20261019.md` 里已经定位清楚：转换需要 page key，
key 只在解锁之后存在，而**引擎早就按明文库建好了**——于是标记每启动一次就被重新延后一次
（boot matrix 至今记着 `privacy / conversion staged → db=PLAINTEXT marker_left=True`）。

S1 分出了"判定"与"完成"（`preflight_store`/`finish_store`），S2a 抽出了装配并让 IPC 能换上下文，
**S2b 就是把两者接起来**：需要 key、没有 key、但有 key 来源时，**先不建任何东西**，
等用户解锁后在同一个进程里完成。

## 2. 机制

```text
run_forever:
  pre = preflight_store(...)
  if pre.sealed and SORA_SEALED_BOOT:
      holder = CoreContextHolder(sealed_context(pre, auth_token))   # 无 store、无 engine
      boot   = SealedBoot(pre, holder, auth_token, ...)
      holder.current.on_vault_unlocked = complete_after_unlock       # LATE_BOUND
  else:
      paths, engine, applied = finish_store(pre)
      holder = CoreContextHolder(assemble_runtime(...).ctx)

  vault.unlock(正确密码)  →  continuity.py 触发 ctx.on_vault_unlocked()
      → SealedBoot.complete():
            finish_store(pre)          # ← 转换在这里，engine 仍未存在（字面事实）
            assemble_runtime(...)      # 39 个 store / RunController / gateway
            holder.swap(ctx)           # 换上下文 + **把已连接 socket 的 emitter 搬过去**
      → start_runtime(rt)              # pumps 与 gateway 这时才起
```

要点：
- `sealed_context` 只给 `token / data_dir / health_fn / vault_service / paths`，
  `db_ok()` 恒 False（`/health` 报 degraded，而不是假装 ok）。
- `SealedBoot.complete()` **幂等且可续**：先记下 engine 再装配，重试不会建第二个 engine，
  第二次调用返回 None。
- **解锁回复用的是完成后的状态**：触发发生在状态载荷组装**之前**，所以面板收到的
  `vault.state` 里 `conversion_pending` 已经是 `false`，不需要额外 emit。
- 完成失败**不吞**：解锁本身成功了，但用户要的东西没到位，把失败报成成功才是更坏的谎；
  `complete()` 可续，重试解锁是真恢复路径（`continuity.py` 注释写明）。

## 3. 为什么开关默认关

`SORA_SEALED_BOOT` 默认 off。理由不是保守，是设计 §3.D 自己写的**证伪条件**：
sealed 窗口里"Core 已 READY 但没有 store"，**壳渲染成什么样（U1/U3）从未验证过**。
在没量之前把行为默认打开，等于用"已知限制（转换不落）"去换"未知的看起来坏了"。
S4（壳侧解锁屏）才是翻默认的那一步；在那之前开关的作用是让**机制可以被真实地跑一遍**，
这正是 `core/scripts/verify_sealed_boot.py` 做的事。

## 4. 证据

### 4.1 真 Core 端到端（`verify_sealed_boot.py`，8/8）

```text
PASS  the install starts as plaintext with a staged conversion   [db=PLAINTEXT marker=True]
PASS  a sealed boot still reaches READY                          [READY seen]
PASS  it WAITED: the database is still plaintext and the marker is intact
PASS  the socket authenticates during the sealed window          [hello.ack]
PASS  a store-backed command answers unavailable while sealed    [error/unavailable]
PASS  the unlock is answered with the finished conversion state  [vault.state conversion_pending=False]
PASS  the SAME socket is then served by the assembled runtime    [core.snapshot_state]
PASS  the conversion LANDED                                      [db=ENCRYPTED marker=False]
SEALED_BOOT_VERIFY_OK
```

最后一行是**这条遗留第一次被真实读数证明修好**：同一台机器、同一个进程、同一条 WS 连接，
解锁把明文库换成了加密库，标记被消费。

### 4.2 单测（`test_sealed_boot_s2b.py`，4 项）

开关默认 off / `sealed_context` 只提供保险库 / **错误密码不触发完成、正确密码触发**
（走真实 IPC + WS，不是读源码）/ **解锁先于引擎时转换写入**（不启 uvicorn 的端到端）。

### 4.3 变异与负对照

```text
NEG1 开关恒 False（=产品默认行为）        -> verifier FAILED  ← 负对照：脚本量的确实是开关的效果
NEG2 sealed 谓词恒 False                 -> verifier FAILED
MUT3 解锁不再触发完成                     -> 2 项单测红
MUT4 去掉"解锁成功"判断                    -> SURVIVED（见下，**不是缺口**）
```

**MUT4 的幸存是合理的**：错误密码走的是 `VaultServiceError` 异常路径，
`await unlock(...)` 直接抛出，判断之后的代码**根本不执行**——也就是说
`status.state == "unlocked"` 这个条件是**防御性**的，今天没有任何输入能走到
"没抛异常但状态不是 unlocked" 的分支。记在这里，免得下次有人把它当成测试有牙。

### 4.4 一个我自己造的假阴性

第一版"转换写入"测试用的是**手搓的玩具表**，结果报 `converted file unreadable; removed`。
追下去：adoption 的证明是**用 key 真读一次 `app_meta`**（`backup.py:511-516`），
而我的库里没有那张表。**是夹具不真实，不是产品缺陷**——改成真跑迁移建库后一次通过。
（这条写进测试的 docstring，因为它是"夹具必须先像真的"的又一个实例。）

## 5. 门禁（默认路径一个字没变）

```text
e2e_ui.py                     -> UI_E2E_OK（12 步）
e2e_vault_privacy.py          -> VAULT_PRIVACY_E2E_OK（11 步）
verify_vault_boot_matrix.py   -> VAULT_BOOT_MATRIX_OK（七例逐字不变——**开关 off，矩阵那条
                                  privacy/转换 staged 仍然是 PLAINTEXT+marker_left=True**，
                                  那条的变化由 verify_sealed_boot.py 负责量）
全量 pytest                   -> **3085 passed / 9 skipped / 0 failed**
ruff 0.16.8 / doc_claims      -> All checks passed / DOC_CLAIMS_OK
```

**被既有门禁抓到两处结构性回归**（都已修，且是"改判据不如改回结构"的正面例子）：
`test_companion_life.py` 的锚点 `logger.info("starting core providers=` 被我改成了多行调用 →
把日志调用改回单行（值先算出来），**只动形状不动语义**；
`test_life_loop.py` 固定的是 A5 停机次序与心跳门控，抽取后名字变成 `runtime.*`/`rt.*` →
按新名字更新判据，断言本身（次序、门控条件）一字未改。

## 6. 未做

- **U1/U3 仍未量**：sealed 窗口里壳渲染成什么样（设计把它列为最重要的未知项）。
  这是**翻转默认开关之前**必须做的事，下一片的第一件事。
- **S3**：谓词扩展到完整语义、重写"两种保险库模式都一样"这句（修好后对隐私库就是假的）文案、
  `conversion_supported` 的语义。
- **S4**：壳侧解锁屏（Core 已 READY 但没有 store 时不能渲染成"Core 挂了"）。
- **S5**：崩溃注入（§6.183 那条未复现的 `PERF_ALL_FAILED` 同族方法）。
- 矩阵脚本**没有**加 sealed 行：它的模型是"READY + 最终库状态"，表达不了"先等、解锁后才落"；
  那条由 `verify_sealed_boot.py` 专门覆盖（分工写进两边的 docstring）。

## 7. 复现

```powershell
cd core
uv run python scripts/verify_sealed_boot.py      # 真 Core + 真 WS，8 项，约 40 秒
uv run pytest -q -c pytest.ini ../tests/test_sealed_boot_s2b.py
uv run python scripts/verify_vault_boot_matrix.py  # 默认路径，七例
```
