---
feature: provider-readings-honest
status: 已实现并复测（P-136，壳那一条线）
updated: 2026-10-24
---

# P-136：设置里的读数要读，不要猜

## 1. 缺的是什么

「模型与声音」那一栏把四个状态并排放在用户眼前 ✓：对话、每个 profile、语音 / TTS、
**实时多模态 / Omni** ✓。前三行都来自真实读数 ✓，**Omni 那一行是硬编码的「未配置」** ✗——
即使 Omni **已经配置** ✓，页面仍然说未配置 ✗。

这不是排版问题 ✓：`health.providers.omni` 一直是 `configured` / `disabled` ✓
（`resolve_provider_status()` 在 Omni 设置存在时就写 configured ✓），壳只是从来没读它 ✗。

## 2. 这一片做了什么

- **`omniLabel` 读 `health.providers.omni`** ✓：`configured` → 已配置 ✓、`needs_profile` →
  已设 Key，未开启档位 ✓、`disabled` → 未配置 ✓、其它值原样显示 ✓（不替 Core 编词 ✓）。
- **还没读到 health 时**说「尚未读取」✓ 而不是猜「未配置」✗。
- **同一栏的「对话」行**原本在 health 未到时也会落到「未配置」✗，一并改成「尚未读取」✓
  （加载完成后的映射不变：`disabled` → 离线 ✓、配置了但 profile 没有标签 → 未配置 ✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_provider_readings_honest.py -q
3 passed          # Omni 读 providers.omni / 不再硬编码 / 未读到时不猜

$ cd shell && pnpm lint && pnpm build
exit=0            # vue-tsc --noEmit 过；22 bundle

$ cd core && uv run python scripts/e2e_ui.py
19 步全过（含「设置：diag」与「no page errors」；「模型与声音」整栏在这条旅程里渲染进 DOM）
```

**两条负对照**（改回后 3 passed ✓）：

| 负对照 | 改动 | 结果 |
|---|---|---|
| 硬编码 | Omni 行改回 `<span class="muted">未配置</span>` | 两条红 ✓（绑定没了 + 硬编码又回来了）|
| 猜 | 两个 label 的 `尚未读取` 改成 `未配置` | 一条红 ✓（第一拍就在猜）|

## 4. 边界（这一片**没有**证明的）

- **没有验证 Omni 真的可用** ✓：`configured` 只说明「设置存在」✓（与 `resolve_provider_status`
  的语义一致 ✓），**没有连接任何 Provider** ✗（零 Provider 纪律 ✓）。
- **没有 e2e 断言每一行的文字** ✓：设置旅程渲染整栏 ✓、页错误仍生效 ✓，但「Omni 已配置时
  显示已配置」需要真配置 ✓，**没有在 CI 里造这个状态** ✗。
- **profile 行的 `可用 / 未配置` 没有改** ✓：它来自 `model.profiles` 的 `available` ✓，
  本来就是读数 ✓。

## 5. 来源

- 纪律：AGENTS.md「读数必须诚实」「不能把不可用能力宣称为已完成」✓
- 读数来源：`core/src/sora/ports/status.py`（`resolve_provider_status` ✓）
- 存根：`shell/src/App.vue`（`providerLabel` / `omniLabel` ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-136