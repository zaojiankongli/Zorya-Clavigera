---
feature: 「有字就算对」的断言，正是那句错话活下来的原因
status: done；端到端 + 灵敏度控制
updated: 2026-10-29
---

# P-366 一个只数长度的断言

## 1. 上一轮的边界

> **没有真网关验证这句文案**：503 是**探针**测出来的，不是产品回合里测出来的；**用户看到的整条链路
> （回合失败 → 气泡 → 这句话）仍然没有端到端读数**。

**而这条链路本来就有现成的假网关**——`model-failure.e2e.mjs` 起一个本地 HTTP 故障服务器，第一个请求就返回
**429**，全程**不花一分钱**。所以「没有端到端读数」不是缺工具，**是缺一句断言**。

## 2. 那句断言长这样

```js
assert.ok((await page.locator('.chat-row.assistant [data-testid="chat-run-error"]')
  .first().innerText()).length > 0);
```

**只要求「有字」。** 于是无论那句话是「服务忙」还是「去检查 API Key」，**都算通过**——
**一个只数长度的断言，让一句错话活了很久。**

这解释了为什么 P-365 改文案时整棵树没红：**门根本没读那句话。**

## 3. 改成读内容

```js
const rateLimitLine = (await failedRow.locator('[data-testid="chat-run-error"]').innerText()).trim();
assert.match(rateLimitLine, /忙|稍后|排队|过载/, `HTTP 429 must be explained as busy: ${rateLimitLine}`);
assert.doesNotMatch(rateLimitLine, /API Key|密钥/, `HTTP 429 must not blame the key: ${rateLimitLine}`);
```

刷新之后也断言一次（第 257-259 行那处同样只数长度）：

- **两条失败文案都不许提 key**（这两次失败没有一次是鉴权失败）；
- **限流那条在重载后仍然读作「忙」**——即 Core 存下的 reason 能原样穿回来。

## 4. 灵敏度控制（关键）

把 `runErrorHttpKind` 里 429/5xx 那一支**临时删掉**，让它们退回旧的泛泛句子：

```
AssertionError [ERR_ASSERTION]: HTTP 429 must be explained as busy:
  模型服务返回了错误（检查 API Key、模型名和额度）。
    at model-failure.e2e.mjs:235
```

**抓住的正是那句错话本身。** 恢复后：`model-failure e2e passed 7 step(s)` / `MODEL_FAILURE_UI_E2E_OK`。

## 5. 验证

```
$ uv run python scripts/e2e_model_failure.py
MODEL_FAILURE_UI_E2E_OK          (7 steps, local fault server, no paid requests)
$ uv run python scripts/shell_lint.py
SHELL_LINT_OK
```

## 6. 边界

- **端到端只覆盖 429**：503 与 429 走同一支判断（`busy`），所以「接线是否正确」由 429 证明；
  **「503 也进这一支」仍然只有单测级证据**（`core-error-text.test.mjs` 里逐状态断言）。
- **`provider_error`（网关自报错）仍未分类**：它不带状态码，**这一片没有动它**。
- **鉴权文案（401/403）没有端到端读数**：假网关只造 429 与中途断流，**没有造 401**。
- **句子仍然只由 reason 文本决定**：Core 若改结构化字段，正则静默失效（P-365 已记）。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。