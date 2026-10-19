---
feature: converted-db-serves-vault-key
status: 已实测（env-key 与 vault-key 两 case 全 PASS，CONVERTED_DB_SERVES_OK）；已注册 perf_all 的 vault 组件
updated: 2026-10-19
baseline: HEAD e74a9b5 + 本片改动
---

# U5 收口：转换后的库在「保险库派生钥匙」下也能跑一轮对话

## 1. 缺口

设计 `privacy-vault-conversion-design-20261019.md` U5 记录得很准：

> 「转换后的库真的能跑一轮对话」只在便利库/显式钥匙下测过；**保险库派生钥匙下没有同样的读数**。

原来的 `core/scripts/verify_converted_db_serves.py` 只跑 **`SORA_DB_KEY`** 一条路径：
转换、服务、重启都用环境变量钥匙。但用户真实路径是**建了保险库**——钥匙在启动时由
`startup_unlock()`（便利库走 DPAPI）给出，环境里**没有** `SORA_DB_KEY`。

## 2. 改动

同一脚本改为跑两个 case：

| case | 钥匙来源 | 步骤 |
| --- | --- | --- |
| `env-key` | `SORA_DB_KEY` | 明文库 → 暂存 marker → 转换 → 起 WS 跑一轮 → 重启再跑一轮 |
| `vault-key` | 便利保险库（DPAPI，启动期自解锁） | 先建便利库 + 完成 onboarding，再明文库 → 暂存 marker → **无 env key** 转换 → 起 WS 跑一轮 → 重启再跑一轮 |

关键实现细节：`_session()` **先从环境里剥掉任何 `SORA_DB_KEY`**，再按 case 显式注入。
否则 vault-key case 在外层环境有该变量时会静默退化成 env-key case——测了等于没测。
`tests/test_converted_db_serves_coverage.py` 把这条与「两个 case 都在」都钉住。

## 3. 真跑读数

```text
[env-key]   created=PLAINTEXT converted=ENCRYPTED marker_consumed=True
            turn={'send_ok': True, 'send_type': 'conversation.ack', 'messages': 2, 'marker_read_back': True}
            turn_after_restart={...同上...}  db=ENCRYPTED   PASS
[vault-key] created=PLAINTEXT converted=ENCRYPTED marker_consumed=True
            turn={'send_ok': True, 'send_type': 'conversation.ack', 'messages': 2, 'marker_read_back': True}
            turn_after_restart={...同上...}  db=ENCRYPTED   PASS

cases: {"env-key": true, "vault-key": true}
CONVERTED_DB_SERVES_OK
```

耗时 **17.3s**（首次）／21.0s（经 `perf_all` 包装）。

## 4. 进门禁

注册为 `perf_all` 的 **vault** 组件第 4 个成员 `converted-db-serves`（gates、
非 long_running、timeout 300s）。真跑：

```text
perf_all --component vault
  sealed-boot 2.7s / vault-boot-matrix 71.0s / conversion-crash-windows 15.1s /
  converted-db-serves 21.0s
  ran 4 step(s) in 109.7s   PERF_ALL_OK
```

## 5. 诚实边界

- 「跑一轮对话」用的是离线模型（`offline: true`），不触网、不花 Provider 预算；
  这验证的是**钥匙路径 + 加密库可读写 + WS 回合/回读**，不是模型质量。
- 便利库的 DPAPI 解锁只在**当前 Windows 用户**下成立；换用户/换机时它本就会拒绝启动
  （矩阵里是既知拒绝），本片没有改变那一语义。
- 只测了「转换 → 服务」；**隐私库（sealed）下先解锁、再服务同一轮**由 sealed boot 的
  旅程/探针覆盖，不在本片。
- `vault-key` case 仍先完成 onboarding（与真实安装一致），没有单独测「建库但未完成 onboarding」。
