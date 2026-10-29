---
feature: 把「哪几条旅程没上产物」从手工问题变成一条机械规则
status: done；含一次「空转声明」的现场读数
updated: 2026-10-29
---

# P-351 「every」只有在有东西强制它的时候才是真的

## 1. 前情

P-346 / P-347 / P-348 三轮里，「还有哪几条旅程没上产物」这个答案**都是我手工数出来的**，而且两次数错
（先说一条、再说三条、然后说「every」而实际缺四条）。**只要答案靠人数，它就会一直错。**

## 2. 先找一条机械判据

判据来自一次意外的读数。我给当时认为是「缺口」的五条旅程做了同一个控制——把
`SORA_E2E_CORE_EXE` 指到不存在的路径：

```
e2e_goal             -> GOAL_UI_E2E_FAILED
e2e_float            -> SHELL_FLOAT_E2E_FAILED
e2e_copresence_shared -> COPRESENCE_SHARED_E2E_FAILED
e2e_vault_privacy    -> VAULT_PRIVACY_E2E_FAILED
e2e_skills           -> SKILLS_PANEL_E2E_OK        ← 没有失败
```

**`e2e_skills` 在假路径下仍然是 OK。** 去看它的旅程文件：

```js
const server = await createServer({ server: { port: 0 }, logLevel: "silent" });
const browser = await chromium.launch();
… ready: { host: "127.0.0.1", port: 1, token: "t", version: "0", data_dir: "" } };
… throw new Error(`unsupported bridge call: ${command}`);
```

**它起的是 vite，桥是打桩的，从来不启动 Core。** 所以它不是「漏掉的旅程」，而是**纯前端测试**；
把它加进打包成员，会得到一个「跑在产物上」的绿灯，**而实际上一个字节的产物都没被碰过**。

这给出了判据：

> **一条旅程可打包，当且仅当它 import `coreTarget.mjs`。**

因为 `coreTarget.mjs` 是唯一读 `SORA_E2E_CORE_EXE` 的地方——不 import 它，就永远跑源码树。

## 3. 按判据补齐，然后把它钉住

`JOURNEYS` 补到 **12 条**（新增 `goal`、`float`、`copresence_shared`、`vault_privacy`）：

```
[  ok  ] e2e_ui_packaged.py  every journey that launches Core runs against the packaged Core
                             (207.8s)
PERF_ALL_OK
```

新门 `test_every_journey_that_launches_core_is_run_against_the_artifact`：

- 扫 `shell/e2e/*.e2e.mjs`，**import 了 `coreTarget.mjs` 的**必须在 `JOURNEYS` 里；
- **纯前端测试**（现只有 `_skills-panel.e2e.mjs`，带理由）**不得**在 `JOURNEYS` 里；
- `JOURNEYS` 里不能有对不上文件的名字。

两个方向都做了负对照：

```
控制 A（从 JOURNEYS 去掉 goal）：
  AssertionError: these journeys launch Core but are NOT run against the packaged
  artifact: ['goal.e2e.mjs']. …            FAILED

控制 B（把 skills 塞进 JOURNEYS）：
  … does not launch Core, so running it against the artifact would prove nothing
  -- it must not be in JOURNEYS             FAILED
```

## 4. 于是描述可以重新说「every」

P-348 我把描述从「every」改成枚举，因为**当时没有东西保证 every**。现在有了：

```
"every journey that launches Core runs against the packaged Core"
```

**这句话现在是可执行的**：缺一条就红。前面的枚举（8 条里的 12 条之 8）**本来就是错的**，而且还会再错。

## 5. 边界

- **判据覆盖「启动 Core 的旅程」，不覆盖其它成员**：`shell-cargo-test`、`shell-build`、`shell-lint`、
  `shell-visibility`、`shell-face-shape` **不受这条门约束**，它们该不该上产物**没有判断**。
- **纯前端测试只有一个条目**：将来若新增第二个，必须手工加进 `FRONT_END_ONLY` 并写理由；
  **门不会自己发现新的纯前端测试**（它会以「该在 JOURNEYS 里」的形式报错——这是安全的失败方向）。
- **`sealed-window.probe.mjs` 不在任何一侧**：它不是 `*.e2e.mjs`，门看不见它。
- **打包成员现在 207.8s**：是 `perf_all` 里最贵的成员（超过 `session_stability` 65.4s 三倍）。
  它**不进 `verify_tree`**，所以日常门未受影响；但**完整档将接近 1050s**（下一次完整跑才能量准）。
- **一条旅程通过不等于它证明了产品**：十二个绿灯说的是「产物在这些路径上不崩、行为与源码树一致」，
  **不是「功能对用户可用」**。
- **依然是零 Provider、没有安装包、没有签名、没有干净机**。