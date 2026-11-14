---
feature: vault-service-shutdown-close
status: 已实现（run_forever 关闭时释放全局 resolver；2 项测试全过）
updated: 2026-10-19
baseline: HEAD f536dec + 本片改动
---

# VaultService 关闭路径：单实例也会释放进程级 resolver 了（R8 剩余半）

## 1. 背景

R8 的「两个 VaultService」已由 S2a 消除：两个构造点条件互斥（`app.py` preflight 仅在有
vault 文件时建、`assemble_runtime` 仅在 preflight 没建时兜底），每次启动至多一个实例。
但另一半点一直留着：**这个单实例从不 `close()`**。

`VaultService.__init__` 调用 `_register_db_key_resolver()`，往 `sora.store.db` 的模块级
resolver 注册一个闭包；`close()` 才注销。进程一次性退出时无所谓，但：

- 同进程再次 `create_engine`（测试、未来嵌入式 Core）会被上一个 vault 的 resolver
  继续喂钥匙 —— 2026-10-17 实测「构造一个 VaultService 再丢掉，新库一开始就是密文」；
- 这正是 `close()` 的 docstring 写明存在的理由。

## 2. 改动

`run_forever` 的 `finally` 里，在 `await dispose_engine(engine)` **之后**：

```python
_vault_service = (
    getattr(runtime.ctx, "vault_service", None)
    if runtime is not None
    else getattr(holder.current, "vault_service", None)
)
if _vault_service is not None:
    _vault_service.close()
```

- **两种形状都覆盖**：正常装配走 `runtime.ctx`；sealed 启动若一直未解锁（`runtime is None`）
  走 `holder.current`（preflight 建的 service）；
- **顺序**：engine disposal 之后才 close——store 还在时撤销 resolver 会与 disposal 竞争；
- 注释写明「一次性 CLI 看不见、进程内复用是泄漏」的原因，避免下一个人以「生产无影响」删掉。

## 3. 测试（新增 `tests/test_vault_service_shutdown_close.py`，2 项）

1. **行为**：建便利库 → `VaultService.startup_unlock()` → 断言 `_db_key()` 非空 →
   `close()` → 断言 `_db_key()` 为 None；再 close 一次（幂等）仍为 None。
   正对照保证「解锁后确实有钥匙」，否则该断言是空的。
2. **源码顺序**：`run_forever` 里 `dispose_engine(engine)` 早于 `_vault_service.close()`；
   且 sealed 的 `holder.current` 分支与正常的 `runtime.ctx` 分支都在。

## 4. Verification

```text
uv run pytest -q -c pytest.ini ../tests/test_vault_service_shutdown_close.py
  2 passed in 2.46s
uv run ruff check src ../tests
  All checks passed
```

全量 pytest 见汇总 §1.6（本片末回填）。

## 5. 诚实边界

- 这是**资源卫生**，不是用户可见行为变化；一次性 CLI 进程退出本来就会释放内存。
- 没有测「`run_forever` 真正跑完再在同进程建库」的端到端形状（那需要进程内 uvicorn 生命周期，
  成本高）；行为测试直接验证 close 的语义，源码测试固定住接线顺序。
- 不改变 R8 的另一半结论（实例数已是 1）；也不涉及 P-02 / P-01。
