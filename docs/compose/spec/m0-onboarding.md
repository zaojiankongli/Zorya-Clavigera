---
feature: m0-onboarding
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: 4d3bb257fe20936b606ab17255997cc4d7b34099..cceeae9404e24564769d0b552b02140362653a20
---

# M0：Onboarding 最小入口

## Report

**What was built** — Technical Setup 层最小引导：`OnboardingService` 状态机 `install_ready → vault_ready → capability_selected → completed`；创建 Vault（convenience/privacy）、称呼可跳过、能力透明（零 Provider + sqlite_vec）。WS 命令 `onboarding.*`；壳主窗三步向导，完成后回到状态页。HTTP `GET /onboarding` 供调试。

**Verification** —
- `uv run pytest -q`：PASS **34**
- `uv run ruff check`：PASS
- `pnpm build`：PASS

**Journey log**
1. `_save(nickname=None)` 曾把「跳过」当成「不改」；改用 `_UNSET` 哨兵区分「不改」与「清空」。
2. 完整 Mutual Introduction / 首次共同经历按路线图留给 M1+，本片只做 Technical Setup。

## [S1] Problem

M0 工作包要求「初次相识与共同塑造」的本地最小入口：Vault、称呼可跳过、能力透明和零 Provider。当前壳只有 Core 状态页，没有首次启动引导。

## [S2] Design

### 范围（M0 子集）

仅 **Technical Setup** 层，不做 Mutual Introduction / First Shared Experience / 对话。

状态（存在 SQLite `app_meta` 或独立表）：

```text
install_ready
-> vault_ready
-> capability_selected
-> completed
```

- 称呼可选，可随时跳过；不阻塞 completed。
- 能力透明：展示当前 providers 全 `disabled` 与可选 `sqlite_vec`。
- 未完成 onboarding 不阻止 health/设置查看。

### 协议命令

| type | payload | 回复 |
|---|---|---|
| `onboarding.status` | `{}` | `onboarding.state` |
| `onboarding.set_vault` | `{mode, password?}` | `onboarding.state` |
| `onboarding.set_nickname` | `{nickname}` | `onboarding.state` |
| `onboarding.skip_nickname` | `{}` | `onboarding.state` |
| `onboarding.ack_capabilities` | `{}` | `onboarding.state` |
| `onboarding.complete` | `{}` | `onboarding.state` |

`onboarding.state` payload：

```json
{
  "state": "install_ready|vault_ready|capability_selected|completed",
  "vault_mode": "convenience|privacy|null",
  "vault_exists": true,
  "nickname": null,
  "providers": {"chat":"disabled", "...": "disabled"},
  "sqlite_vec": "disabled|enabled:...|unavailable",
  "data_dir": "..."
}
```

规则：

- `set_vault`：vault 已存在则拒绝重复创建；convenience 在非 Windows 上明确失败。
- privacy 创建时必须带 password；不把 password 写入日志。
- `complete` 仅在 `capability_selected` 之后允许（或已有 vault）。

### 壳 UI

主窗在 Core ready 且 state≠completed 时显示向导：

1. 选择 Vault 模式（推荐 convenience；privacy 需密码）
2. 称呼（可跳过）
3. 能力透明：列出零 Provider + 数据目录
4. 完成 → 进入状态页

### 存储

`onboarding_state` 单行表（id=1, state, vault_mode, nickname, updated_at）。迁移 `0003_onboarding`。

## [S3] Out of Scope

- 完整 Mutual Introduction / 首次共同经历
- Provider 配置向导与 API Key
- 浮窗/语音开关
- 备份恢复引导

## Tasks

- [x] T1: 迁移与 onboarding 服务 — acceptance: 状态可读写，非法转移被拒 (covers: S2)
- [x] T2: IPC 命令 — acceptance: WS 上 status/set_vault/set_nickname/skip/ack/complete 可用 (covers: S2; depends: T1)
- [x] T3: 壳向导 UI — acceptance: 未完成时显示引导；完成后回到状态页 (covers: S2; depends: T2)
- [x] T4: 测试 — acceptance: pytest 覆盖状态机与 vault 创建边界 (covers: S2; depends: T2)
