# 390px 布局：空态开场建议被输入框挤出可见区（2026-10-13）

状态：**已修复（2026-10-13）**——`.chat-log` 在 ≤700px 加高度下限；验证见 §3。

## 0. 发现过程

不是计划里的一项，是 `perf_all.py` 完整档复跑时由
`e2e_appearance.py` 的既有断言「mobile starter must not be clipped by
composer」当场抓出来的——**这条门一直在，只是本轮之前没人跑完整档**
（quick 档跳过全部 e2e）。这不是新写一个断言去证明新写的代码对，而是
既有断言拦住了既有缺陷，属于门禁最该起作用的那种情况。

## 1. 根因

探针（Playwright 挂真实组件量真实盒子，探针已删）在 390×844 下量到：

| 元素 | 高度 |
|---|---|
| `section.conversation-area` | 484px |
| `div.conversation-heading` | 70px |
| `section.recent-card`（近况卡 D2.2） | 38px |
| `section.life-card`（她的生活卡） | 58px |
| `div.conversation-footer` | 26px |
| `div.chat-pane` | 234px（= 484 − 上面几项 − 12×4 gap） |
| `.composer` | 124px |
| **`.chat-log`** | **98px** |
| `.chat-empty`（含开场建议的空态） | 149px |

`App.vue` 的 ≤700px 规则给 `.conversation-area` 定死
`height: max(420px, calc(100dvh - 360px))`，而近况卡与生活卡是 D2 之后
新增的两个消费者——它们没有挤占任何东西，只是**把 chat log 剩下的高度
压到了 98px**，而空态要 149px。于是三条开场建议落在 `.chat-log` 的
`scrollHeight` 181 里、`scrollTop` 为 0，视觉上位于输入框（composer）背后：
**不可见、也不可点**（`elementFromPoint` 落到 composer 上）。

注意 `.sora-app` 在 ≤700px 是 `height: auto`，所以不是页面被裁，是**卡片
内部**的分配问题。

## 2. 修法

`ChatPane.vue` 的 ≤700px 段加一条 `.chat-log { min-height: 176px; }`
（= 空态实测 149px + `.chat-empty` 在 ≤700px 的 padding 8/12 + 余量）。

为什么落在 ChatPane 而不是 App.vue：App.vue 的 `<style scoped>` 到不了
子组件内部元素（第一版就写在 App.vue，量出来毫无变化）。高度分配的所有
权在持有这个元素的组件里，跨组件改内部布局本来就是错的形状。

为什么是给 log 加下限而不是让空态变矮：三条开场建议是这个窄屏上少数
几个「她先开口」的入口，砍掉它们等于砍功能；而输入框本来就能让
（`min-height: 56px` 的 textarea 按需增长，124px 里有 68px 是富余）。
176px 落地后：log 176 / composer 124，开场建议完整位于 log 可见区内且
不与 composer 重叠（`starterAboveComposer: true`,
`overlapsComposer: false`）。

## 3. Verification

- 探针（vite + Playwright 真实组件，量后已删）：390/430/480px 三档，
  修复后 `chat-log` 176px、开场建议 `bottom=638` 在 log `bottom=657` 内、
  与 composer 无重叠；修复前同位置是 98px / 579、重叠 47px。
- `perf_all.py --only shell-appearance-e2e` → **1 step ok**，
  `PERF_ALL_OK`（修复前同一门 `GATING FAILURES: shell-appearance-e2e`）。
- `shell_build.py` SHELL_BUILD_OK、`vue-tsc --noEmit` 零错误。

## 4. 顺带：冻结包过期（同一轮 perf_all 抓到的第二项）

完整档还报了 `frozen-smoke` 失败：断言 `health["providers"] ==
resolve_provider_status()` 不成立，实际载荷少 `decision` 一项。

**不是产品缺陷，是产物过期**：`decision` 是 `8a7666b`（2026-10-11）加进
`PROVIDER_STATUS` 的，而 `core/dist/sora-core/` 的 mtime 是 2026-10-04。
门是对的——`native-desktop-acceptance.md` §1.2 早就写过「下一次改完 Core
仍要重冻，否则这条障碍会原样复现」，这次原样复现了。修法是重跑
`build_core_exe.ps1`（本机 execution policy 需 `-ExecutionPolicy
Bypass`），不在门上放松断言。
