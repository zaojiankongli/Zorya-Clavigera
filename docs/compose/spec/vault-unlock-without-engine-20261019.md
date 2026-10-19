---
feature: vault-unlock-without-engine
status: U6 已审查并测试（startup_unlock 不依赖 engine；便利库/隐私库两形状）
updated: 2026-10-19
baseline: HEAD 5dd9b3b + 本片改动
---

# U6 收口：`startup_unlock()` 到底需不需要 engine？——不需要，且现在有测试

## 1. 问题

`privacy-vault-conversion-design-20261019.md` U6 记录：S1/S2a 把保险库的构造与
`startup_unlock()` 提前到 engine **之前**，但「它是否偷偷依赖 engine 存在」从未审计。
若依赖，sealed boot 的排序前提就是假的。

## 2. 审计结论（读码 + 行为测试）

`VaultService.startup_unlock()` 的实际函数体只有：

- `self._vault.exists()` 检查；
- `self._vault.unlock()`（便利库走 DPAPI；隐私库无密码则抛 `VaultUnlockError` 被记录）；
- 返回 `self._status()`（其中 `_database_is_encrypted()` 只读文件头，文件不存在返回
  `None`「无法判断」，**不创建文件**）。

**不 import、不调用任何 engine/DB API**；resolver 在 `__init__` 注册，解锁与否只改变
resolver 的返回值，与 engine 生命周期无关。

## 3. 测试（新增 `tests/test_vault_unlock_without_engine.py`，3 项）

1. **便利库 + 无 DB 文件**：`startup_unlock()` 成功 → state=unlocked；`_db_key()` 非空
   （正对照：之前为 None）；`db_path.exists()` 仍为 **False**（没有副作用建库）；
   无文件时 `db_encrypted is None`（「无法判断」，不是乐观的 False）。
2. **隐私库 + 无 DB 文件**：`startup_unlock()` → sealed；`_db_key()` 为 None；无 DB 文件。
3. **静态**：`startup_unlock` 源码里不出现 `engine` / `create_engine`——将来若有人在这里
   摸 store，这个测试会先红，而不是等某个未测的 boot 排序暴露。

## 4. Verification

```text
uv run pytest -q -c pytest.ini ../tests/test_vault_unlock_without_engine.py
  3 passed in 2.24s
uv run ruff check src ../tests
  All checks passed
```

全量 pytest 见汇总回填。

## 5. 诚实边界

- 这只证明 `startup_unlock` 自身不需要 engine；**不**证明 `assemble_runtime` 里所有
  后继闭包都不依赖「ctx 已完整」（那是设计 U2，仍未逐项审计）。
- 本片没有改产品代码；U6 的答案是「原设计成立」，因此不需要改动。
