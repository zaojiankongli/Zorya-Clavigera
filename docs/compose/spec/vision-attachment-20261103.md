# 视觉端口：她能不能看见你发的图 — 2026-11-03

入站消息链把图片字节落进对象仓（`inbound-message-chain-20261103.md`），消息行记
`modality="image"` 与资产引用。但模型收到的永远是一段文本——**她看不见**。这一片
补上「看图」这一层，并且把两种诚实的失败写进提示：未配置视觉模型时不许假装，
看图失败时不许假装。

## 范围

- `core/src/sora/ports/vision.py`（新增，L1）
  - `VisionClient` 端口：`describe(images=[(bytes, media_type)], prompt) -> str`。
  - `DisabledVision`：零 Provider 默认，调用即拒绝。
  - `OpenAICompatibleVision`：chat/completions + `image_url` data URL；
    单图上限 `MAX_IMAGE_BYTES = 4 MiB`，单次上限 `MAX_IMAGES_PER_CALL = 4`；
    失败只抛不带响应体的错误码（`vision_gateway_error 503` 一类）。
  - `vision_profile_from_env()` / `vision_settings()` / `build_vision()`：
    env > provider-env 文件 > disabled，与语音、向量同一套优先级。运行时入口是
    `resolve_face("see")`；`build_vision` 供离线脚本与测试（同 `build_synthesizer`）。
- `core/src/sora/provider_env.py`：`SORA_VISION_PROFILE`（disabled /
  openai-compatible 两档，默认 disabled）、`SORA_VISION_BASE_URL`、
  `SORA_VISION_MODEL`、`SORA_VISION_API_KEY`（DPAPI 加密），归入「感知」组；
  跑 `scripts/generate_provider_env.py` 生成 Rust 白名单与设置页表单。
- `core/src/sora/ports/status.py`：`providers.vision` 报 configured /
  needs_profile / disabled（与 TTS 同构：有密钥没档位时给出准确的下一步）。
- `core/src/sora/runtime/runs.py`
  - 构造参数 `vision`；`_run_stream_body` 在拼完系统提示后追加**视觉注记**。
  - `_vision_note(media_assets)`：只挑 `image/*`；未配置时说「你看不到图片内容，
    不要猜测，也不要假装看见了」；读不到字节、看图失败各有一句实话；
    成功时是「（对方发来 N 张图片，内容：…）」。
  - 看图失败/成功一并报给健康看板的 `vision` 部件（`health.PARTS` 里 `models`
    与 `vision` 是两个部件）。
- `core/src/sora/app.py`：`resolve_face("see")` 装配视觉端口，未配置时落到
  `DisabledVision`（与朗读、识别同一套兜底形状）。
- `core/src/sora/capability/faces/registry.py` + `builtin_faces.py` +
  `capability/assembly.py`：新增 `see` 槽与 `vision-openai` 面（家族
  `openai_vision`），所以 `capabilities.list` 里看得到它，档位开关
  （`SORA_VISION_PROFILE=openai-compatible`）与必需键也由面声明。
- 管理端概览页（`shell/src/admin/AdminOverview.vue`）：把 `health.get` 的
  `providers` 逐项渲染，看图这一格在其中，不再单独硬编码一行（与 TTS、Omni
  同一套「读数要读不要猜」纪律）。
- `tests/test_vision_attachment.py`（新增 19 条）：disabled 档位明说看不见且
  **不去读字节**、配置档位把描述放进提示、纯文本回合没有注记、看图失败仍然
  结束回合且提示说实话、字节读不出来说实话、`build_vision` 的三种配置形态、
  `providers.vision` 三态、设置页那一行绑真读数、`see` 槽装着视觉面、
  `resolve_face("see")` 按配置构造。

## 语义

- 视觉注记按**内容哈希**缓存：`object_key` 就是内容哈希，同一张图再次被
  引用时复用上一次的观察，不再付一次模型调用；观察写回那条消息行的
  `media_assets[].seen`（`alt` 是发送方的说明，两者不混）。见
  `vision-description-cache-20261103.md`。
- 未配置视觉模型时**不读字节、不发请求**：`disabled` 档位下 `_vision_note`
  在读取之前就返回，零 Provider 默认不被这条增强绕开。
- 注记加在系统提示尾部，不混进 `user_text`：用户说的话与「系统对这张图的观察」
  是两件事，混在一起会污染记忆抽取与检索。
- 与 TTS 同一种计量约定：语音合成也没有单独的预算维度，视觉沿用同一约定。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_vision_attachment.py`
  → 12 passed。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_vision_attachment.py
  ../tests/test_provider_readings_honest.py` → 15 passed。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_vision_attachment.py
  ../tests/test_model_face_routing.py ../tests/test_capability_catalog.py
  ../tests/test_provider_env_schema.py` → 73 passed（目录里多了 `see` 槽，
  六个原有的面不受影响）。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_provider_env_schema.py
  ../tests/test_adr_packages.py ../tests/test_adr_tables.py
  ../tests/test_architecture_layers.py` → 31 passed（白名单 48 键、6 个分组）。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → SHELL_LINT_OK / SHELL_BUILD_OK。
- `cd core && uv run python scripts/e2e_settings_form.py` → 27 步全 PASS
  （新字段进表单，条件显示仍然成立）。
- 全量：`cd core && uv run pytest -q` → 4349 passed / 10 skipped / 0 failed。

## 诚实清单（未做项）

- 没有本地视觉模型：档位只有 `openai-compatible`，端侧推理不在范围。
- 观察缓存没有失效策略：同一内容哈希永远命中第一次的描述；换视觉模型后
  旧描述仍在（要重看需要换模型或清 `seen`）。
- QQ 适配器不解析语音段，所以目前只有图片能进来。
