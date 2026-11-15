---
feature: shell-technical-error-boundary
status: 已实现并经真渲染（appearance e2e 12 步，新步读到中文句 + 技术原因）；静态栅栏 3 项
updated: 2026-10-19
baseline: HEAD f3fa4aa + 本片改动
---

# 第三类错误文案：直接边界上的技术原因（P-08 的第一半）

## 1. 前两类已收，第三类一直裸着

- 第 1 类：IPC **code** → 中文（`coreErrorText.ts` + 覆盖测试）；
- 第 2 类：`gateway.status` 的封闭错误**值** → 中文（`gatewayErrorText.ts`）；
- 第 3 类（本片）：**绕开 code 边界的原始文本**——直接 `invoke(...)` 的拒绝、Core
  payload 里的 `error` 字段、渲染器异常、浏览器 API 异常。

2026-10-19 逐个读了赋值点，实测仍会被用户读到的原始英文：

| 位置 | 来源 | 修前用户看到 |
| --- | --- | --- |
| `ProviderConfig.vue` load/save | Tauri `provider_config_get/set` | `write provider config failed: ...` / `CryptProtectData failed` |
| `useBodySurface.ts` | Tauri `body_*` | Rust 英文拒绝原样进横幅 |
| `useCompanion.ts` refresh | Tauri `core_status` | 同上 |
| `useCompanion.ts` restart | Tauri `core_restart` | 同上 |
| `useCompanion.ts` 录音 | `getUserMedia` DOMException | 浏览器英文 |
| `useCompanion.ts` 转写 | `voice.transcribe` 的 `payload.error` | Core 英文诊断 |
| `SettingsPanel.vue` 迁移 | `migration.prepare` 的 `p.error` | Core 英文诊断 |
| `AvatarStage.vue` 加载/挂载 | 动态 import / Live2D 异常 | 渲染器英文 |
| `ChannelsPanel.vue` 采纳 | Tauri `provider_config_set` | 已被上一片手工包成「技术原因」 |

`ChannelsPanel` 已经发明了正确的形状（`渠道设置没能生效（技术原因：…）`），但它是**一处手写**；
其余八处没有。本片把这个形状提成一个模块，九处共用。

## 2. 实现

新增 `shell/src/lib/userFacingError.ts`：

```ts
export const TECHNICAL_DETAIL_LABEL = "技术原因";
export function describeTechnicalFailure(sentence: string, cause: unknown): string
```

- 句子永远是中文、在前提；原始文本**不丢**（那是排查唯一线索），放在「技术原因：」之后；
- cause 为空返回裸句子，不会渲染空的「技术原因：」。

接入点与句子：

| 文件 | 句子 |
| --- | --- |
| ProviderConfig.vue | Provider 配置读取失败 / Provider 配置没能保存 |
| useBodySurface.ts | 桌面窗口操作失败 |
| useCompanion.ts | 读取 Core 状态失败 / 重启 Core 失败 / 无法开始录音 / 语音识别失败 |
| SettingsPanel.vue | 迁移包准备失败 |
| AvatarStage.vue | 形象加载失败 |
| ChannelsPanel.vue | 渠道设置没能生效（改用共享 helper，行为不变） |

`send()` 的 catch 走共享渲染器的 `errorSentence`：那条路径 rejects 的已经是
`describeCoreError(...)` 产出的中文句子，所以只取它的 `message`（`String(error)` 会带上
英文的 "Error: " 前缀）；`Error` 之外的抛出物把字段编码出来，没有任何可读内容时退回
共享的「操作失败」。静态测试对这一点有注释说明，只固定直接边界。

## 3. 真渲染（不是只读源码）

`shell/e2e/appearance.e2e.mjs` 新增一步：mock 的 `provider_config_get` 在
`window.__providerConfigFail` 为真时抛出生产同形的英文拒绝
（`read provider env failed: EACCES`），旅程打开「模型与声音」后读**屏幕上**的
`.provider-section .error`：

- 必须 `startsWith("Provider 配置读取失败")`；
- 必须同时含「技术原因」和原始英文（诊断没被丢掉）。

真跑 `e2e_appearance`：**12 步全 PASS**（原 11 步 + 新步），截图
`dist/appearance-e2e/technical-error-detail.png`。`e2e_ui` 仍 **12 步 PASS**。

## 4. 静态栅栏

`tests/test_shell_technical_error_text.py`（3 项）：

1. helper 必须导出固定标签与函数，空 cause 不得渲染空标签；
2. 每个直接边界必须用 helper，且保存了对应的中文句子；`ProviderConfig` /
   `useBodySurface` / `AvatarStage` 里不得再有 `error.value = String(`；
   `useCompanion` 只固定四条直接边界句子（`send()` 那条路径经 `errorSentence` 取原文，不被误伤）；
3. 旅程仍注入生产同形英文并断言**渲染出的**中文句与技术原因——删掉渲染断言会红。

## 5. 诚实边界

- **只覆盖有真实入口的边界**：`audio/probe.ts` 的 `phase:"error"` 仍把英文放进事件，
  但当前没有 UI 读取它；本片没有凭空给它造一个面。
- **动态构造的 IPC code（34 处）仍不在覆盖测试范围内**——这是 P-08 的另一半，
  需要把 code 收成闭集，未做。
- **不是所有路径都真渲染**：只有 Provider 读取失败这条在浏览器里注入并断言；
  body/save/录音/转写/形象加载的失败没有旅程注入（或需要改 Rust/媒体权限），只有静态栅栏。
- 本轮没跑冻结产物 / 真实 Tauri 窗口（与既有边界一致）。

## 6. Verification

```powershell
cd shell; pnpm build                    # vue-tsc + vite，exit 0，1996 modules
cd ../core
uv run python scripts/e2e_appearance.py # 12 PASS, APPEARANCE_UI_E2E_OK
uv run python scripts/e2e_ui.py         # 12 PASS, UI_E2E_OK
uv run pytest -q -c pytest.ini ../tests/test_shell_technical_error_text.py `
  ../tests/test_core_error_text_covers_codes.py ../tests/test_conversion_entrance_ui.py   # 18 passed
uv run ruff check src ../tests scripts ../scripts   # All checks passed
```
