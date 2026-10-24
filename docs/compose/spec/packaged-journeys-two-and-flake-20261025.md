---
feature: packaged-journeys-two-and-flake
status: 已实现并复测（P-168：产物上的旅程扩到两条；修掉一处真跑才现形的时间 flaky）
updated: 2026-10-25
---

# P-168：两条旅程 + 一处真跑才现形的 flaky

## 1. 这一片的两件事

### 1.1 产物上的旅程从一条变成两条

P-167 的成员只跑设置旅程。产物能服务设置页，**不能证明它能承载一段对话**（写记忆、遗忘、再学）——
一条旅程会让整个另一半悄悄不被检查，而成员照样报 ok。现在成员依次跑 `ui` 与 `memory`，**每条各自
打 OK/FAILED**，任一条失败即整员失败。

### 1.2 一处时间断言是 flaky 的（真跑出来的）

`inner-space.e2e.mjs` 里「一条消息的时间在重载前后不变」比的是 `chat-time` 的 **`.last()`**。这条旅程
十几步之前刚把自主性打开、**心跳会真跑**，于是两条读数之间可能插进一条新的主动消息，`.last()` 就指向
另一条消息——断言变成「两条不同消息的时间相等」。

实测：全量 `perf_all` 在 **04:06** 炸过一次（`expected: '04:06'`），单独重跑即绿。**这不是产品缺陷，
是断言写错了对象**——但它会周期性把全量门打成红的。

修法：把比较**锚在那条具体消息上**（按气泡文本定位 `article`，再读它的 `chat-time`），新消息插进来
也不影响。

### 1.3 顺带：wrapper 报别人的名字

`e2e_inner_space.py` 成功时印 `life-project e2e passed …`——失败日志里因此会出现「life-project e2e failed」
而实际崩的是 inner-space 那一员。改成自己的名字。

## 2. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_inner_space_flake_and_member.py -q
    3 passed          # 两条旅程 / 时间断言按消息锚定 / wrapper 说自己的名字

    $ cd core && uv run python scripts/e2e_ui_packaged.py
    E2E_TARGET packaged=C:\…\sora-core.exe
    PACKAGED_JOURNEY_OK ui in 10.8s
    PACKAGED_JOURNEY_OK memory in 10.9s

    $ cd core && uv run python scripts/e2e_inner_space.py
    INNER_SPACE_E2E_OK 33 step(s)
    inner-space e2e passed 33 step(s)

**负对照**：把时间比较改回 `.last()` → `test_the_time_assertion_is_anchored_to_one_message` 红；
还原后 3 passed。

## 3. 全量 perf 的一次失败与它的结论

`perf_all` **39 步**里 **38 步绿**，唯一红的是 `shell-inner-space-e2e`（就是 §1.2 那处 flaky）。
修掉后单跑该员 **33 步绿**。这一轮没有重跑整套 39 步（时间成本）——所以「P-168 之后整套 perf 全绿」
**这句话我没有证据**，只能说到「唯一失败的成员已修并单跑复绿」。

## 4. 边界（这一片**没有**证明的）

- **没重跑整套 perf**（见 §3）：其它 38 员是**修 flaky 之前**的读数 ✗；
- **产物上仍只有两条旅程**（ui / memory）：其余七条只有源码树那一次 ✗；
- **签名、干净机安装**照旧没做 ✗；
- **flaky 只被观测到一次**（04:06）：修法有明确机理，但没有「连续跑 N 次都不红」的统计证据 ✗。