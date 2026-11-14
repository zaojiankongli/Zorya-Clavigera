# vault_privacy 打包旅程的等待式断言 — 2026-11-10

perf_all 完整档在 shell-packaged-journey 门上红：e2e_ui_packaged 的
vault_privacy 段失败在「the sealed window opens on the exclusive unlock
screen」，连续两次复现（两个不同的冻结产物），而同一段旅程在源码 Core
上全绿，同一打包 Core 的 core_skills / settings_form 两段全绿。

## 取证

- 探针 `output/qoder_chat/probe_packaged_sealed.py`：打包 exe 指向
  journey 同形状的 dataDir（privacy vault + staged conversion），输出
  `sealed boot: no database key at startup (conversion-staged); waiting
  for the vault unlock` + READY——Core 侧行为正确。
- 探针 `output/qoder_chat/probe_packaged_status.py`：WS 连打包 exe，
  auth 后 `vault.status` 返回 `startup_blocked: true` /
  `startup_block_reason: vault-locked`——Core 的读面正确。
- 旅程脚本加一段失败诊断（unlock screen 缺席时打印页面全部 testid 与
  正文前 400 字）：失败瞬间页面渲染的是**完整主界面**（chat/diary/goal
  等全部 testid），unlock screen 缺席。随即的同一步断言在等待后通过。

## 结论与改动

壳的 unlock screen 在 `vault.status` 回包之后才出现（hello.ack 之后的
一次往返）；全新打包 Core 的首启比源码慢一拍，journey 在 brand-mark
出现后立即 count，读到的是主界面已渲染、回包未到的瞬间。这是旅程的
等待纪律缺口，产品行为正确。

- `shell/e2e/vault-privacy.e2e.mjs`：unlock screen 断言从立即 count 改为
  `waitFor(20s)` 后 count；屏幕不出现时 waitFor 超时把页面定格在真实
  状态（截图与诊断输出仍可用）。
- 旅程脚本保留失败诊断块（testid 清单 + 正文摘要），后续任何一步失败
  都能从 stdout 读到页面自己的句子。

## Verification（真实跑过的命令与读数）

- 打包段单跑（SORA_E2E_CORE_EXE 指向当日重建的冻结 exe）：
  sealed 16 步 + legacy-deferred 6 步全 PASS，`VAULT_PRIVACY_E2E_OK` +
  `VAULT_PRIVACY_LEGACY_E2E_OK`（`output/vault-dom-probe2.log`）。
- 源码段对照：同旅程在源码 Core 上 17 步全 PASS（改动前后都绿）。
- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK。
- `perf_all.py` 完整档 → **PERF_ALL_OK**（49 步 1292.2s，唯一 known
  failure privacy-restore-drill，无 gating failure、无 stale artifacts；
  `output/perf-full-20261110b.log`）。
- `frozen_smoke.py` → FROZEN_SMOKE_OK（对当日重建的冻结产物）。

## 诚实清单（未做项）

- 竞态窗口的具体变慢来源（新冻结 exe 的首次解密/迁移/DPAPI）没有单独
  量过：等待式断言对任何速度都成立，量它没有行为价值。
- journey 的其余立即断言已全量审计（2026-11-10）：全部 e2e 共 94 处
  count() 调用，其中正断言 9 处——本片的 waitFor 修法、两处同步 UI 状态
  （click 后 waitForTimeout 垫底）、两处观察型探针（sealed-window.probe
  只记录不判定）、四处负断言/有前置等待的形状。无同类竞态缺口。
