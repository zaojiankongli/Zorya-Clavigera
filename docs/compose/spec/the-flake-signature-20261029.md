---
feature: 抖动的签名第一次被抓到——以及一个我做了却撤回的实验
status: 证据已捕获；**没有修好**，改动已撤回
updated: 2026-10-29
---

# P-362 `e2e_inner_space` 的 `18:17 !== 18:16`

## 1. 多轮以来第一次拿到失败现场

前几片我写过好几次：「`inner_space` 的抖动**仍未解释**」，并列过被推翻的假设（内存压力、磁盘、并发）。
这一轮的整棵树**红在了它身上**，而 P-349 装的失败日志把现场留了下来：

```
INNER_SPACE_E2E_FAIL AssertionError: the time on a message must not change when the page reloads
'18:17' !== '18:16'
   at inner-space.e2e.mjs:1345
```

同一断言在 `output/playwright/inner-space/failure.txt` 里还有一份**更早的**现场：

```
'08:52' !== '08:51'
```

**两次都是差一分钟。** 这排除了「随机超时」那一类解释：它稳定地表现为「同一个位置差一分钟」。

## 2. 这条断言想问什么，以及它实际问到了什么

```js
const anchoredTime = async () =>
  page.locator("article", { hasText: "我先记一下" }).last()
      .locator('[data-testid="chat-time"]').innerText();
const timeBefore = await anchoredTime();
await page.reload(...);
const timeAfter = await anchoredTime();
```

注释（P-57 / P-168）写着这条坑的历史：**实时气泡曾用「到达时刻」、重载后用行的 `created_at`**，
于是时间在刷新后变了。P-168 又把 `.last()` 从「所有消息」收窄到「这条文案」。

**但收窄到「这条文案」仍然不是「这条消息」**——只要她说过两次同一句话，`before` 和 `after` 就可能各取
一条不同的行。**差一分钟，正是两条相邻消息的样子。**

## 3. 我做了一个实验，它失败了，所以我撤回了它

假设：应当锚到**消息本身**。每行上有 `data-message-id`，于是改成按 id 取：

```js
const anchorId = await page.locator("article", { hasText: "我先记一下" }).last()
                    .getAttribute("data-message-id");
page.locator(`article[data-message-id="${anchorId}"]`)...
```

**结果：超时——重载后那个 id 的行没有被渲染。**

```
waiting for locator('article[data-message-id="bee41b65-…"]').locator('[data-testid="chat-time"]')
```

历史是**分页**的（`HISTORY_PAGE`），刷新后那一行不一定在页内。**所以「按 id 锚」在这条旅程里不成立**。

我接着写了一个「先断言文案唯一，再比较」的版本，但随后那次运行的产物**行号与我的改动对不上**
（产物仍指向 `1345`，而我编辑后断言已经移位）——**我无法证明那个版本验到了什么**。

**所以我把整个实验撤回了**（`git checkout -- shell/e2e/inner-space.e2e.mjs`）。
提交一个我自己读不通产物的改动，比留着这个问题更糟。

## 4. 这一片实际交付的

- **抖动的签名**：同一位置、**差一分钟**、两次独立捕获（`18:16/18:17`、`08:51/08:52`）；
- **一条被证伪的修法**：按 `data-message-id` 锚不可行（历史分页，重载后该行不渲染）；
- **一条仍未验证的假设**：文案不唯一导致两次读到不同行；
- **一个不许旅程再长的预算门**（P-361，见 `ui-e2e-budget-20261029.md`）。

## 5. 边界

- **抖动仍未修**：这一片把它从「不知道是什么」推进到「知道是差一分钟、知道 id 锚不通」，**但它还会红**。
- **「文案不唯一」没有直接证据**：我没能在失败瞬间数出 `article` 的个数。下一步应当**在失败时把匹配数
  一起打出来**，而不是靠推断。
- **`08:5x` 那次的成因与 `18:1x` 是否同一件事，也未证明**：两次签名相似，**而 P-350 已经推翻过我一次
  同类推断**。
- 预算门只固定 `ui.e2e`，与抖动无关；两者只是同一回合里发生。
- 没有安装包/签名/干净机/真模型。