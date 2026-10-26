---
feature: diary-write-no-reply
status: 定位到根因候选（P-256：处理器跑了，请求没有回音）
updated: 2026-10-27
---

# P-256：处理器跑了，请求没有回音

## 1. 一步一步量出来的

| 问题 | 测量 | 结论 |
|---|---|---|
| 按钮在不在？ | `button:true` | 在 |
| 能不能点？ | `busyBefore/After:"false"` | 没被禁用，点得到 |
| 处理器跑了吗？ | `lastWrite:{"started":true}` | **跑了** |
| 请求回来了吗？ | 之后既无 `written` 也无 `error` | **没有回音** |

在 `writeNow()` 的**第一个 await 之前**写一个 `{started:true}` 标记，标记出现了 —— 这一条否证了 P-254 的猜测（处理器没跑）。
真正卡住的是下一行：`await props.send("diary.write" ...)` —— 这个 promise **既不 resolve 也不 reject**。

## 2. 一个可以解释全部现象的假设

旅程用的是冻结的 Core 产物；`diary.write` 是 P-244 才加的命令。若那个产物早于 P-244，Core 根本没有这条命令，
**不回任何报文**（既不成功也不报错）—— 于是请求永远悬着（本片量到的），`soraTestRpc` 也返回 `undefined`（P-252 量到的）。
**这条假设还没验证**：要重建冻结产物再跑一次。

## 3. 这一片做成的（永久改进）

- 卡片暴露 `data-diary-busy`（按钮是否在忙）；
- 卡片暴露 `data-diary-last-write`（Core 的回话或错误）；
- `writeNow()` 有 catch（失败也可读），以及第一个 await 之前的 started 标记。

三层合起来，让「点了没反应」第一次可以在 DOM 上**分段定位**。

## 4. 边界

- **根因只是候选**：没有重建产物验证；
- **记录页仍无浏览器证据**；
- `started` 标记留在生产代码里（诊断用，很小、无副作用）。


## 5. 假设被否证（P-257）：旅程跑的是源码 Core，不是冻结产物

读了 `shell/e2e/coreTarget.mjs` ✓：默认目标是 `core/.venv/Scripts/python.exe` + `-m sora` ✓，**只有**设了 `SORA_E2E_CORE_EXE`
才用打包产物 ✓；我这些运行都没有设它 ✓。

所以 **Core 里确实有 `diary.write`** ✓——「测的是旧程序」这个假设 **不成立** ✗。

这也说明本片最重要的产出不是假设，而是**那张分段表** ✓：它把这十轮里我能猜的两件事（处理器、产物）都排除了 ✓。

**下一个要量的东西** ✓：Core 的 stderr（`dist/journey.log` 里没有 diary 行 ✓，说明请求可能根本没到 handler ✓，或者到了但静默失败 ✗）。

**边界**：仍然没有记录页的浏览器证据 ✗；仍然不知道 `props.send` 为什么不 settle ✗。

## 6. 第二层也排除了（P-258）：命令确实在派发表里

在源码 Core 上直接读运行时派发表：cmd: diary.write / registered: True / handler: diary_write。

所以 Core 认识这条命令，旅程跑的也是这份源码。被量掉的三层假设：按钮不可点（P-254）、处理器没跑（P-256）、测的是旧产物（P-257）、
Core 不认识命令（本片）。剩下的怀疑只剩一处：壳的 props.send("diary.write", ...) —— 请求可能根本没发出去
（dist/journey.log 里没有 diary 行，正是这一侧的迹象）。

边界：仍无记录页证据；没有量「壳到底发没发」——需要在 send 里计数或打日志，下一片第一件事。
