---
feature: saved-audio-minutes
status: 已实现并复测（P-91）
updated: 2026-10-21
---

# P-91：保存的语音占多少分钟

## 1. 缺的是什么

retention-capacity-v1 §4 的 CapacityModel 里有一格叫 `saved_audio_minutes` ✓——**语音占多少分钟** ✓。

P-88 把「**媒体的字节**」量出来了 ✓，但**那一格是空的** ✓（读数里没有分钟 ✓），
而**语音恰恰是最重的那部分** ✓（**一条 WAV** ✓——**每秒几十 KB** ✓，**一天几十条就是好几 MB** ✓）。

## 2. 这一片做了什么

**从 WAV 头里把时长读出来** ✓——**头里写着它自己的字节率** ✓，
所以时长是**量出来的** ✓，**不是估的** ✓。

- **读不回来的那些**（**保险库封着的对象** ✓）**报成「读不到几件」** ✓，
  **不当成零分钟** ✓（**那一格会写明** ✓）。
- **设置页摆出来** ✓：「**保存的语音 X 分钟**」 ✓、**图片多少字节** ✓。

## 3. 门禁

- `tests/test_capacity.py`：**12 项** ✓（**两秒的语音是两秒** ✓——**不是两分钟** ✓，
  **而且那一格没有落进「量不到」** ✓）。
- ruff 全范围 **All checks passed** ✓（0.16.8 ✓，与 uv.lock 一致 ✓）。
- pnpm build ✓（**vue-tsc 过** ✓，**0 个类型错误** ✓）。
- 全量 pytest：**3426 passed, 9 skipped, 2 warnings in 916.78s (0:15:16)** ✅（exit 0 ✅，在 core/ 下跑 uv run pytest -q，不带路径参数 ✅；总数 3409 → 3426 ✅，**没有一项倒退** ✅；+17 正好是**那两个新文件** ✅——`tests/test_capacity.py` 的 **12 项** ✅ 与 `tests/test_disk_full.py` 的 **5 项** ✅）。

## 4. 边界（这一片**没有**证明的）

- **只量 WAV** ✓——**别的音频格式**（比如 webm ✓）**量不出来** ✓，
  会落进「**读不到**」那一格 ✓（**不是零** ✓）。
- **这一片没有给语音定保留策略** ✓——**语音资产是被消息引用的** ✓（§2：「媒体/附件 → 用户资产
  → 按引用和策略」 ✓），而**策略本身还没有** ✓（**这是以后的事** ✗）。
- **测的是替身文件** ✓（**一个只有头的 WAV** ✓），**没有真机录过** ✗。

## 5. 来源

- 规格：docs/spec/retention-capacity-v1.md §4（saved_audio_minutes ✓）、§2（媒体是用户资产 ✓）
- 存根：core/src/sora/application/capacity.py（`saved_audio_minutes` ✓）、
  shell/src/components/SettingsPanel.vue（**那一行** ✓）
- 承接：docs/compose/spec/capacity-growth-20261021.md（P-88：读数 ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-91
