---
feature: diary-write-observability
status: 部分完成（P-254：卡片把 Core 的回话暴露到 DOM；测量显示**处理器没跑**）
updated: 2026-10-27
---

# P-254：把 Core 的回话暴露到 DOM（然后量到「处理器没跑」）

## 1. 做法

日记卡片根节点多一个 :data-diary-last-write：writeNow() 把 diary.state 的 {type, written, kind}
（或错误信息）写进去。这样「点了没反应」可以在 DOM 上读出原因，不必依赖测试 RPC（P-252 已证它不代理这条命令）。

## 2. 量到的结果

    diag card2: {"lastWrite":null,"before":"false","button":true,"note":false,"today":false,...}

lastWrite 是 **null**——也就是说 **writeNow() 从头到尾没有设置过它**，连 catch 分支也没走到。
结合 P-253（按钮被点到、页没出现），现在的结论是：**点击没有让 writeNow() 执行**，或者它执行了但在
第一行就抛了（lastWrite 的赋值在 send 之后）。

## 3. 边界

- **没有定位原因**：下一个怀疑对象是「用 element.click() 点一个 :disabled 的按钮不会触发 handler」——
  但那需要先量 busy 的值；
- **data-diary-last-write 只在 writeNow 里被写**：若处理器没跑，它就一直是 null，**看不出区别**；
- 记录页仍然没有浏览器证据。

## 4. 这一片的净产出

- 一条**永久的可观测性**：卡片根节点能读出上次写页的结果（或错误）；
- 一条**否证**：lastWrite 为 null ⇒ 之前七轮里「按钮点到了」这句话**不等于「处理器跑了」**。
