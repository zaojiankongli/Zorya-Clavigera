---
feature: 503「队列已满」被翻译成「检查 API Key」——错的那一句
status: done；行为测试（不是源码字符串测试）
updated: 2026-10-29
---

# P-365 一把好用的 key，被建议去检查

## 1. 上一轮的读数有一处不准

P-364 我写：agens 生成「两次超时」，并写着「**我读不到它的状态，只能读到没回**」。

**这一轮按产品自己的请求形状再打一次（`stream: true`，见 `ports/model.py:307-311`），状态立刻出来了**：

```
http=503 {"error":{"message":"ServiceUnavailableError: OpenAIException -
                 The request queue is full.","code":"503"}}
```

**所以：非流式探针挂住（90s/120s），流式探针明确 503。** 我上一轮把「我的探针形状不对」写成了
「读不到状态」——**形状是我的选择，不是它的沉默**。

## 2. 然后顺着这条 503 往下看，撞到一句错话

Core 会把状态码附在 reason 上（`ports/model.py:121-122`）：

```python
suffix = f" (HTTP {status_code})" if status_code is not None else ""
super().__init__(f"model_provider_{code}{suffix}")
```

而壳把它**丢掉**了：

```ts
const base = raw.split(" ")[0];          // ← (HTTP 503) 在这里被扔掉
return RUN_ERROR_TEXT[base] ?? RUN_ERROR_FALLBACK;
```

于是**每一个** `model_provider_http_error` 都变成同一句：

> 模型服务返回了错误（**检查 API Key、模型名和额度**）。

**在 503 队列满的真实读数面前，这句话让用户去检查两件恰恰没问题的事**（key 是好的、模型名是对的），而
**完全没有提「服务忙」**。

## 3. 先证明它能红，再改

壳没有 JS 测试运行器（只有 eslint 与 build），但这个模块**能被 Node 直接 import**（Node 24 的 type
stripping），所以这句文案可以**按行为**验，而不是按源码字符串验：

```
$ node e2e/core-error-text.test.mjs        # 改之前
AssertionError [ERR_ASSERTION]: model_provider_http_error (HTTP 503)
  -> 模型服务返回了错误（检查 API Key、模型名和额度）。
     (queue full is busy, not a key problem)
```

**红得正是地方。** 然后改：

```ts
export const RUN_ERROR_HTTP_TEXT = {
  auth: "模型服务拒绝了这次请求（API Key 或权限）。到设置里核对密钥与模型名。",
  busy: "模型服务现在很忙（排队已满或过载）。稍后再发一次；也可以先用离线模型。",
} as const;

export function runErrorHttpKind(status: number) {
  if (status === 401 || status === 403) return "auth";
  if (status === 429 || status >= 500) return "busy";
  return null;
}
```

`describeRunError` 现在解析 `HTTP nnn` 再分派；**其它状态（400 等）保持原来那句**。

## 4. 验证

```
$ node e2e/core-error-text.test.mjs
CORE_ERROR_TEXT_OK

$ uv run pytest ../tests/test_run_error_text_status.py -q     # 1 passed
$ uv run python scripts/shell_lint.py                        # SHELL_LINT_OK
$ uv run python scripts/shell_build.py                       # SHELL_BUILD_OK
```

测试里刻意加了**两个方向**的否定断言：5xx/429 **不许**提 key（把人支开），401/403 **不许**说成「稍后再试」
（把权限问题说成噪音）。**一个方向对了、另一个方向错了，同样是坏文案。**

## 5. 边界

- **只覆盖 `model_provider_http_error` 一个类**：`provider_error`（网关自报错）仍然是一句泛泛的
  「模型服务报错了」，**它也可能藏 503**。
- **状态码只从 reason 文本里解析**：如果哪天 Core 改成结构化字段，这个正则就静默失效（不会报错，只是
  退回旧句子）。**没有门会提醒这件事**。
- **`429` 被归为「忙」**：对本项目是对的（每分钟限额），但**限额与过载对用户的动作其实不同**
  （一个是「等一分钟」，一个是「它坏了」）——这一片按「都先等」处理，**并写明这是简化**。
- **没有真网关验证这句文案**：503 是**探针**测出来的，不是产品回合里测出来的；用户看到的整条链路
  （回合失败 → 气泡 → 这句话）**仍然没有端到端读数**。
- **agnes 生成当前仍不可用**（队列满），**音频路线仍等你的决定**（agnes 目录里没有音频模型）。