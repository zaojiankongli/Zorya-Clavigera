---
feature: 产物和源码树在两条 Core 行为旅程上一致；以及我又一次把描述写成假话
status: done；含自我纠正
updated: 2026-10-29
---

# P-348 先用手验证，再决定要不要通向门

## 1. 上一轮的边界

> **六条 ≠ 全部**：`shell-*` 组里还有别的成员……**它们仍然只在源码树上跑**——本片只把「浏览器旅程」
> 这一类搬全，**没有逐个判断其余成员是否该上产物**。

**我没有继续往上堆**，而是先用这份覆盖回答一个只有它能回答的问题：

**产物和源码树，在同一批旅程上行为一致吗？**

挑了两条**测 Core 行为**（不是壳排版）的：

| 旅程 | 测什么 | 为什么关心 |
|---|---|---|
| `e2e_busy` | 忙时停车 / 延迟回复 | **正是 P-315、P-331 修的那条路径** |
| `e2e_qq_pairing` | 网关认领 / 配对 / 重启 | 另一个子系统，且涉及重启 |

## 2. 手工验证（先不进门）

```
$env:SORA_E2E_CORE_EXE='…\core\dist\sora-core\sora-core.exe'

=== busy on the PACKAGED core:
   BUSY_UI_E2E_OK
busy e2e passed 11 step(s)
SHELL_BUSY_E2E_OK

=== qq_pairing on the PACKAGED core:
   QQ_PAIRING_E2E_OK 7 step(s), restarts=1
qq pairing e2e passed 7 step(s)
SHELL_E2E_OK
```

**两条都通过**——产物在忙时停车与网关配对（含一次重启）这两条路径上与源码树一致。

**这是我第一次真正看到「打包的 Core」跑这两条路径**，而不是只看它在源码树上过。

## 3. 然后把读数变成门

既然验过，就把它们固定下来（读数会过期，门不会）：

```python
("busy", ROOT / "core" / "scripts" / "e2e_busy.py"),
("qq_pairing", ROOT / "core" / "scripts" / "e2e_qq_pairing.py"),
```

```
[  ok  ] e2e_ui_packaged.py  … (161.7s)   # 8 条
PERF_ALL_OK
```

**八条只比六条贵了 7.7 秒**（154.0 → 161.7s）：这两条旅程本身很短，代价几乎可以忽略。

## 4. 然后我发现自己在 P-346 写了一句假话

P-346 我把描述从 `three journeys (settings, memory, appearance)` 改成了
**`every browser journey runs against the packaged Core`**，理由是「描述应当说性质，不该说数量」。

**但「every」是假的**：`goal`、`float`、`copresence-shared`、`vault-privacy`、`sealed-window.probe`
**都不在这个成员里**。

**我为了避开「写死数量」这个坑，掉进了「过度概括」这个坑。** 两个坑的共同点是：**描述比事实宽。**

改成枚举：

```
"settings/memory/appearance/inner-space/projects/model-failure/busy/QQ"
" journeys run against the packaged Core"
```

长，但**只有这种形式不会悄悄变成假话**：下一次加旅程，描述里会立刻缺一条，而那条缺失会出现在 diff 里。

实测（重建后）：

```
[  ok  ] e2e_ui_packaged.py  settings/memory/appearance/inner-space/projects/model-failure/busy/QQ
                             journeys run against the packaged Core  (169.5s)
PERF_ALL_OK
```

**这是这条描述在一周内的第四次改动**：`settings journey` → `three journeys` → `every browser journey`
→ 枚举。**前三次都是因为我让描述比事实宽**（少说了两次，多说了一次）。

## 5. 边界

- **还有五条浏览器旅程不在产物上**：`goal`、`float`、`copresence-shared`、`vault-privacy`、
  `sealed-window.probe`。**我这一轮没有逐个验证它们的开关路径**，所以**没有加**。
- **非浏览器成员没有判断**：`shell-cargo-test`（Rust 侧，与打包 Core 无关）、`shell-visibility`（真实Windows
  浮窗）、`shell-face-shape`——它们**不是「浏览器旅程」**，本片没有讨论它们该不该上产物。
- **`sealed-window.probe.mjs` 是 probe 不是 e2e**：它可能不该进任何门，我没有判断。
- **打包成员现在 169.5s**：比六条时的 154.0s 只贵 10%。
- **仍然是零 Provider**；**依然没有安装包、没有签名、没有干净机**。