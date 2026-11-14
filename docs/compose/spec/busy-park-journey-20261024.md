---
feature: busy-park-journey
status: 已实现并复测（P-139，壳/测试那一条线）
updated: 2026-10-24
---

# P-139：忙时提示终于有一条旅程能证明它

## 1. 缺的是什么

P-131 让「她正在忙」有一句话可说，P-133 让这句话在浮窗也看得见——但它**没有端到端证明**。
原因很具体：**所有浏览器旅程都跑在 `SORA_PACING=off`**（即时模式），而 `off` 下**没有任何消息
会被停下**，于是「忙时停车 + 说一句」这条链路**从来没有在真浏览器里被走过一次**。

## 2. 这一片做了什么

**一个新的确定性档位**（`ReplyPacing.park()`，`SORA_PACING=park`）：holds 为真、`peek_busy = 0`、
`dawdle = 0`——忙时**一定**停车。为什么需要它：`human` 档位里**约三分之一的消息她还是会答**
（这是产品行为，`reply_pacing.py` 的第一段就写着），所以「要看到一次停车」的旅程本来是个硬币；
靠重试来凑等于把一次掷硬币换成八次，还要多写一页重试逻辑。**生产永远到不了这个档位**：只有显式设了
`SORA_PACING=park` 才会。

**一条新旅程** `shell/e2e/busy.e2e.mjs` + 包装 `core/scripts/e2e_busy.py`，步骤：

1. 真浏览器 + 真 Core 渲染并完成引导；
2. 把她的作息固定成 00:00–23:59（凌晨跑时「非工作时间」本身就是一种 hold，会让「清掉 busy」之后的消息
   继续停着——那是另一个机制，不是这一片要证的）；
3. 通过协议设 busy override；
4. 在真实输入框发一条消息 → 断言页面上的状态行**是她自己的那句话**（不是空气泡）；
5. 清掉 override → 断言被停下的消息**真的被回答**、状态行**随之消失**；
6. 无页错误。

## 3. 门禁（实跑）

```text
$ cd core && uv run python scripts/e2e_busy.py
PASS  shell renders
PASS  onboarding wizard completes
PASS  the busy override is set in Core
PASS  the parked message is explained with her own words (等一下，我看完这一段。)
PASS  the parked message is answered and the wait line disappears
PASS  no page errors
busy e2e passed 6 step(s) / SHELL_BUSY_E2E_OK

$ cd core && uv run python scripts/perf_all.py --only shell-busy-e2e
[  ok  ] e2e_busy.py   a message sent while she is busy is explained, then answered  (6.4s)
PERF_ALL_OK

$ cd core && uv run pytest -c pytest.ini ../tests/test_performance_catalog.py ../tests/test_reply_pacing.py -q
18 + 14 passed
```

## 4. 过程中量到、并修掉的两个真问题

**（一）旅程「跑过了却报超时」**：第一次直接跑 `busy.e2e.mjs`，六步全 PASS、`BUSY_UI_E2E_OK` 都打出来了，
但进程**不退出**——`pnpm dev` 是 `shell:true` 起的 `.cmd`，`proc.kill()` 只杀掉包装层，vite 和它的 stdio
管道还活着，于是包装脚本等到 **600s 硬期限**报失败。修法：直接 spawn `node node_modules/vite/bin/vite.js`
（不再经过 shell），并在结尾 `process.exit`——结果已经知道了，不许被一个残留句柄改写。

**（二）凌晨跑时「清掉 busy 也不回」**：第二次跑卡在「等被停下的消息被回答」。原因不是缺陷：当时是凌晨，
清掉 busy 之后**「非工作时间」的 hold 接手**，`flush_deferred` 按设计继续拒绝投递（要等上班）。修法：
旅程先把作息固定成整天——测的是 busy 停车，不是作息。

## 5. 边界（这一片**没有**证明的）

- **`peek` 那次仍然无法在旅程里断言**：`park` 档位下她**一定**停车，所以「她偶尔还是会答」这条产品行为
  只有单元测试的负对照覆盖（200 个种子里两种结果都出现），**没有在浏览器里跑**；
- **只证明「停一次、答一次」**：没有在旅程里连发多条、没有验证日额度/冷却（Core 测试覆盖）；
- **没有真机目视**（截图落在 `output/playwright/busy/`）。

## 6. 来源

- 承接：`docs/compose/spec/busy-notice-20261023.md`（P-131：这句话，边界写着「没有 e2e」）、
  `docs/compose/spec/reply-pacing-20261015.md`（holds 与硬币）
- 存根：`core/src/sora/presence/reply_pacing.py`（`park()`）、`shell/e2e/busy.e2e.mjs`、
  `core/scripts/e2e_busy.py`、`core/src/sora/performance.py`（`shell-busy-e2e` 成员）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-139
