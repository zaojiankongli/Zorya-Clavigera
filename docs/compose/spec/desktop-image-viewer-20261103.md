# 桌面端查看入站图片 — 2026-11-03

入站图片已经能从 QQ 取回、落进对象仓、随消息带给 Core（`qq-inbound-media-20261103.md`），
但桌面端只显示一个「图片」标记：引用在壳手上，字节在 Core 手上，却没有一条能用的
读路——`asset.get` 的上限沿用了**消息体**上限 32768，一张普通截图就会被拒。

## 范围

- `core/src/sora/ipc/handlers/conversation.py`：`asset.get` 的上限改为
  `MAX_ASSET_BYTES`（8 MiB，与上传口同一个数）。桥接方能传上来的附件，
  桌面就该能取回去。
- `shell/src/components/ChatPane.vue`
  - 消息带 `image/*` 资产时出现 `chat-image-open` 按钮；点一次取回并渲染，
    再点一次收起。
  - **按需加载**：不点击就不在历史里自动拉整张图（一张图可达数 MB）。
  - 取不回来时显示 `chat-image-error`「这张图打不开了」，按钮回到可点状态。
- `tests/test_asset_get.py`（新增 1 条）：64 KiB 的图片（超过旧上限 32768）
  仍能完整读回，且 `media_type` 正确。
- `tests/test_utterance_modality_surface.py`（新增 1 条）：图片按钮只对
  `image/*` 资产出现、按需加载、失败时说实话。
- `tests/test_shell_testid_inventory.py` + 账本文档：`chat-image-open` 落
  STATIC_ONLY（旅程里没有图片资产），`chat-image-error` 落 FAULT_ONLY；
  钩子总数 306 → 308，两个桶各 +1。

## 语义

- 图片是**用户动作**触发的读取，不是历史渲染的副作用：一条带图的消息在
  列表里只占一行按钮，不会让打开对话变慢。
- 读口上限与写口上限是同一个数字，两个方向不会漂。
- 失败是可见的：不渲染空 `<img>`，也不把错误吞成「没反应」。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_asset_get.py
  ../tests/test_utterance_modality_surface.py ../tests/test_shell_testid_inventory.py`
  → 15 passed。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → SHELL_LINT_OK / SHELL_BUILD_OK。
- `cd core && uv run python scripts/e2e_ui.py && uv run python scripts/e2e_float.py`
  → 32 步 / 6 步全 PASS。
- 全量：`cd core && uv run pytest -q` → 4381 passed / 10 skipped / 0 failed。

## 诚实清单（未做项）

- 图片查看器没有缩放、旋转、另存为；只按容器宽度等比缩放。
- 没有缩略图：每次点开都取原图（付费的是带宽，不是模型）。
- 一张图只能点开一条：同一消息带多张图时只显示第一张。
- `chat-image-open` / `chat-image-error` 只在静态门覆盖，没有浏览器旅程
  （旅程里的回合由文本模型产出，没有图片资产）。
