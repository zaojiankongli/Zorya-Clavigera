---
feature: diary-write-replies
status: 关键测量完成（P-261：Core 回了，而且今天有页了）
updated: 2026-10-27
---

# P-261：Core 回了，而且今天有页了

把诊断窗口从 1.8 秒拉到 **32 秒**，跑一次，读到：

```json
diag card2: {
  "lastWrite": "{\"type\":\"diary.state\",\"written\":false,\"kind\":null}",
  "busyBefore": "false", "busyAfter": "false",
  "before": "false", "button": true,
  "note": false, "today": true
}
```

**两个决定性的读数**：

1. `lastWrite` 里有 `{"type":"diary.state","written":false,"kind":null}` —— **Core 确实回了**。
   前十一轮那句「没有回音」是**错的**：不是没回，是**我的窗口太短**（1.8 秒 / 20 秒都早于回包）。
2. `today: true` —— 卡片上**现在有一页**。

## written:false 怎么读

`written:false` 表示**今天已经有页了**，所以这次没有新写；页是之前那次点击（或启动时的心跳）写下的。
`kind:null` 是回包里没有 kind（因为没新写），**不是**「这一页不是记录」。

## 这一片修正了什么

P-251 / P-253 / P-254 / P-256 / P-259 的结论「请求没有回音」**全部作废**——它们测的是同一个 1.8s/20s 窗口。
真正的结论是：**写页路径很慢**（回包 >20 秒），而壳自己的超时是 30 秒，所以窗口必须**等到回包**而不是等固定秒数。

## 边界

**还没有把这条做成断言**：本轮只是把读数拿到，没改成 `waitForFunction(attr != null, {timeout: 60000})`；
**还没有证明那一页标着「这一页只是记录」**：`note:false`，需要读那一页的 `source_kind`；
**回包为什么慢**没查（可能与心跳的日记锁有关）。
