---
feature: 那条「未解释的失败」——一个写着警告却仍然挂满 30 秒的调用
status: done；已在复现条件下验证修复
updated: 2026-10-29
---

# P-355 `innerText()` 的默认超时把一条注释变成了空话

## 1. 上一轮留下的东西

P-354 顺手撞到：打包成员第一次红，失败在现场 `output/playwright/busy/failure.txt`：

```
Error: timeout waiting for the interest to disappear from the card:
  TimeoutError: locator.innerText: Timeout 30000ms exceeded.
  waiting for locator('[data-testid="life-interests"]').first()
```

我当时写：「我没有解释它」。

## 2. 先量，再猜

| 条件 | 结果 |
|---|---|
| 单跑（打包产物） | **3/3 通过** |
| 按成员顺序先跑前 6 条旅程，再跑 busy | **通过** |
| **有并发重负载**（后台跑 `perf_all --quick`） | **1/2 失败** |

**顺序/资源累积被排除了，负载被抓住了。** 于是有了一个可复现的条件。

## 3. 原因就在那两行注释下面

```js
// The row itself disappears when the last interest goes, so "absent" is success:
// reading innerText from a vanished row times out and reads as a failure.
await waitUntil(
  async () => {
    const row = page.locator('[data-testid="life-interests"]');
    if ((await row.count()) === 0) return true;
    return !(await row.first().innerText()).includes("手冲咖啡");   // ← 30 s
  },
  15000,
  "the interest to disappear from the card",
);
```

**注释说「读一个消失的行会超时、会被读成失败」，而这一行正是这么写的。** `innerText()` 不带参数时用
Playwright 的 **30 秒默认**：如果行在 `count()` 与 `innerText()` 之间被移除，**这次调用会挂满 30 秒**，
而外层 15 秒的预算**根本没有机会再巡一次**——`waitUntil` 的 `while` 循环只在两次调用之间看时间。

运气好时 300 ms 内就重试成功（所以 10 次空闲跑全过）；负载高时那 30 秒窗口被撕开，就红。

**它看起来像产品缺陷，其实是一个测试写法缺陷。**

## 4. 修法：限住那次可能读到已消失行的调用，而不是加总超时

```js
return !(await row.first().innerText({ timeout: 1000 })).includes("手冲咖啡");
```

- **断言一个字没改**：仍然要求那行里不再有「手冲咖啡」，或者整行消失；
- 变的只是「读到已消失元素」这件事**多久放弃**：30 秒 → 1 秒，读不到就抛、被 `waitUntil` 捕获、
  下一轮 `count() === 0` 直接成功；
- **没有提高任何总预算**：外层仍是 15000 ms。

**这不是「把测量改绿」**：一个消失判定不该被一次读操作挂住 30 秒——那 30 秒是 Playwright 的默认值，
不是任何人写下的意图。

## 5. 验证（用同一个复现条件）

```
有并发重负载时（修复前）：loaded run 1 exit=1  SHELL_BUSY_E2E_FAILED
                            loaded run 2 exit=0

有并发重负载时（修复后）：fixed run 1/2/3  exit=0  SHELL_BUSY_E2E_OK（11 步）
```

**1/2 失败 → 3/3 通过。**

## 6. 顺手把结论落实

重建产物后跑打包成员（12 条旅程、而非旧产物）：

```
[  ok  ] e2e_ui_packaged.py  every journey that launches Core runs against the packaged Core  (238.3s)
PERF_ALL_OK                    # 没有 STALE 行
```

（在此之前先在**旧产物**上跑了一次：`PERF_ALL_OK (1 stale-artifact member(s), see above)`——
P-354 加的标记正确地说「这次量的是旧构建」，所以那个绿不算数。）

## 7. 边界

- **只审计了 `busy` 的两处**：`shell/e2e` 里还有 60+ 个 `innerText()` 调用，我扫了一遍并逐个判断了
  `busy` 的两处（另一处等的是文字变化，元素常在，不会挂），**但其余旅程里的没有逐个判断**。
  「元素消失即成功」这个形状**可能还藏在别处**。
- **复现条件依赖并发**：单跑 10 次全过。**这意味着这个缺陷在 CI 上（并行时会重）比在本机更容易出现**，
  也意味着**我这次的红是负载造成的，不是产物差异**。
- **没有加超时上限的静态检查**：没有任何门会阻止下一个 `innerText()` 无参地出现在「消失即成功」的谓词里。
- **`inner_space` 的抖动仍然未解释**：本片只解释了 `busy` 这一条。**两者的失败文本相似但未必同因**——
  而且 P-350 已经推翻过我一次同类推断。
- **依然没有安装包、签名、干净机、真模型。**