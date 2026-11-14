---
feature: sealed-boot-s2a-assembly-and-holder
status: S2a 落地（装配抽取 + CoreContextHolder）；3+1 项测试；真启动与全量套件绿
updated: 2026-10-19
baseline: HEAD b6d8e09（S1）+ 并发切片的工作树改动
---

# 隐私库转换 S2a：把装配抽出来，让 IPC 能换上下文

## 1. 这一片在链条上的位置

S1（`sealed-boot-s1-store-preflight-20261019.md`）把"开店"分成判定与完成。
**S2（sealed boot）要在"解锁后"再走一次"完成"，并在同一个进程里把完整运行时装上**，
所以它需要两件基础设施，本片就是把它们做出来（**行为零变化**）：

1. **装配必须是一个可重复调用的函数**——否则 sealed 路径要复制 `run_forever` 里那 600 多行接线；
2. **IPC 必须能换上下文**——否则解锁后连着的 socket 仍按 sealed 上下文回答（而且事件根本推不出去）。

## 2. 装配抽取（`core/src/sora/app.py`）

`assemble_runtime(pre, paths, engine, applied, auth_token, *, enable_sqlite_vec)` 现在承担
`app.py` 原来 **515–1198 行**的全部内容（约 684 行，逐字搬移、**没有重新缩进**），
返回 `AssembledRuntime`（ctx / runs / life_loop / gateway / embedding / provider_status /
life_snapshot_tick）。

**边界不是猜的**：先做了一次 AST 自由变量分析——把该块**从宿主函数借用的名字**列出来，
结果是恰好六个：`pre, paths, engine, applied, auth_token, enable_sqlite_vec`；
块内**尾部**（1199 行之后：uvicorn、pumps、shutdown）需要的块内绑定是七个：
`ctx, runs, life_loop, gateway, embedding, provider_status, _life_snapshot_tick`。
两者就是函数签名与返回包的全部内容。

**一个差点误判的细节**：第一版分析把 `token` 报成"从宿主借用的名字"，
追下去发现它是 `app.py:813` 那个 `lambda package_dir, token:` 的**形参**——
我的分析没把 lambda 形参算作"块内已绑定"。修正后（减去块内绑定）读数才是对的。
**留这条是因为它和 §6.183/§6.184 的教训同型：探针漏掉一种绑定形状，就会把幻觉写成结论。**

差分形状：`+78 / −22`——搬移本身几乎不产生 diff，这是"逐字搬"的证据（不是重写）。

## 3. `CoreContextHolder`（`core/src/sora/ipc/server.py`）

- 新增 `CoreContextHolder`：唯一被后置写入的是 `holder.current`。
  **为什么不是原地改 ctx**：`tests/test_core_context_contract.py` 把"构造后写 ctx"限制在
  `LATE_BOUND`/`SESSION_STATE` 两张名单（各带理由）；沿用同一 ctx 换 store 要登记约 40 条，
  等于把这道门禁变成橡皮图章。
- `create_ipc_app_over(holder)`：HTTP 处理器与 WS 循环**每次**读 `holder.current`；
  WS 那条额外做一件事——**把 emitter 搬到新上下文**（`attached` 记住它挂在哪个 ctx 上）。
  不搬的话，客户端会"每个命令都有回复、但再也收不到任何事件"。
- `create_ipc_app(ctx)` **保留**为薄包装（`create_ipc_app_over(CoreContextHolder(ctx))`）：
  ~95 个调用点（测试与集成面）一行不改。签名不给 union 类型，宁可多一个入口。
- 生产路径（`run_forever`）现在走 holder，所以这条机制**在真启动里被执行**，不是只为测试存在。

## 4. 测试

| 文件 | 项 | 内容 |
|---|---|---|
| `tests/test_ipc_context_holder.py`（新） | 3 | `create_ipc_app` 仍收裸 ctx；holder 换上下文对 HTTP 请求可见；**在同一个已连接的 socket 上换上下文**——换后命令走新 ctx、**emitter 随之搬走**（在连接**内**断言：断开时 finally 会把它摘掉，在外面断言等于什么都没测） |
| `tests/test_sealed_boot_preflight.py` | 1 改 | 原来那条源码断言指向 `run_forever`；抽取后改为指向 `assemble_runtime`，并**加强**：`run_forever` 自身不得再构造 `VaultService` |

## 5. 门禁（都实跑）

```text
ruff 0.16.8（app.py / server.py / 两个测试）        -> All checks passed
e2e_ui.py                                          -> UI_E2E_OK（12 步，走 holder 的真实 Core + WS）
e2e_vault_privacy.py                               -> VAULT_PRIVACY_E2E_OK（11 步）
verify_vault_boot_matrix.py                        -> VAULT_BOOT_MATRIX_OK（七例逐字不变）
全量 pytest                                        -> 见提交时读数（本轮最后一次全量）
doc_claims.py                                      -> DOC_CLAIMS_OK
```

**过程中被两道既有门禁抓到的两件事（都记下来）**：
1. **`test_core_context_contract.py::test_every_declared_attribute_has_a_reader` 报了
   `remove_emitter` 没人读**：该门只认接收者**字面叫 `ctx`**（或 `self.ctx`）的访问，
   而我把 finally 写成了 `current.remove_emitter(...)`。改法不是放宽门禁，
   而是把 emitter 簿记变量改名为 `attached`、结束清理仍走 `ctx.remove_emitter(...)`
   （两者在每条路径上都指向同一个对象，注释写明这条不变量）。
2. **`test_temp_root.py` 报 `core/sora-run-4vfzq2fx` 留在工作树**：查证后是**我自己**在上一轮
   验证中途 `job_kill` 掉的那个 e2e 留下的 `run_bounded` 捕获目录（父进程被杀，
   finally 没跑）。**不是产品泄漏**，也不是脚本缺陷；删掉后该测试转绿。
   该测试自己的提示写得很对：树上有并发进程时先别下结论、也别删别人的目录。

## 6. 未做（S2b 及以后）

- **S2b（sealed boot 本体）**：`sealed_context(pre, auth_token)`、`complete()`（在
  `finish_store` 之后装配并 `holder.current = ...`）、`vault.unlock` 成功后的触发点、
  以及 `run_forever` 在 sealed 分支下"先服务解锁、后起 pumps/gateway"的次序重排。
  **只有 S2b 完成才能宣称"隐私库的转换能写入"**——本片只是把它的地基铺好。
- **U1/U3 必须先量**：设计 §3.D 自己写了证伪条件——**如果壳在"Core READY 但没有 engine"
  的状态下给不出可用的解锁屏，这套 UX 代价评估就失效，应退回 §3.A**。
  S2b 落地前必须先渲染一次 sealed 窗口（现有旅程没有这种注入）。
- S3（谓词扩展 + 重写"两种保险库模式都一样"文案）、S4（壳侧解锁屏）、S5（崩溃注入）。

## 7. 复现

```powershell
cd core
uv run pytest -q -c pytest.ini ../tests/test_ipc_context_holder.py ../tests/test_sealed_boot_preflight.py
uv run python scripts/e2e_ui.py
uv run python scripts/verify_vault_boot_matrix.py
```
