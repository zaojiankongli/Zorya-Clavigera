---
feature: 那道门的边界其实是它唯一的优点；以及 Core 的 skills 半边第一次被真实 Core 调用
status: done；含灵敏度对照
updated: 2026-10-29
---

# P-357 两件都不大，但都纠正了我自己的话

## 1. 「扩展到 `getAttribute`」这条路本身是错的

P-356 的边界：

> **只查 `innerText` / `textContent` 两族**：`getAttribute`、`isVisible`、`count` 同样有无界默认值，
> **本片没有覆盖**。

这一轮先量爆炸半径：

| 调用族 | e2e 里总数 | 落在谓词内 |
|---|---|---|
| `.getAttribute(` | 33 | **7** |
| `.innerHTML(` / `.inputValue(` / `.isVisible(` / `.boundingBox(` | 10 | **0** |

看起来该扩。**但我去看了那 7 处**：

```js
() => document.querySelector('.avatar-stage')?.getAttribute("data-emotion") === "smile",
await page.waitForFunction(() => document.querySelector('[data-shared-status]')?.getAttribute(...) === "paused");
```

**全部是 `page.waitForFunction` 里浏览器内的 `element.getAttribute`**——同步 DOM API，**没有 30 秒默认、没有
危害**。

而「30 秒默认」是 **Playwright locator 方法**的性质。两种写法**在文本上完全一样**，所以文本扫描**不可能**
把它们分开：把 `.getAttribute(` 加进判据，会立刻报 **7 个假红**。

**而 `.innerText()` / `.textContent()` 带空括号只可能是 locator 调用**（浏览器里它们是属性，不写括号）——
**这才是那道门能成立的原因**，不是巧合，也不是「还没扩展」。

于是我把这一点写进门的 docstring（连同 7/7 的实测），**避免将来有人「热心地」把它扩上去、然后教会大家
忽略这道门**。

## 2. Core 的 skills 那半边，从来没有被真实 Core 调用过

`_skills-panel.e2e.mjs` 是**打桩桥**（P-351 已经量过：假 `SORA_E2E_CORE_EXE` 下它照样 OK）。所以
`skill.list` / `skill.explain` / `skill.enable` … **只有单测**。查证：

```
grep 'skills\.' shell/e2e/*.mjs   ->  0 hits
```

**没有任何旅程叫过 skills 命令。** 于是在 `ui.e2e.mjs` 的日记段之后加了一小段（走真实的 WS `callCore`）：

```js
const skillList = await callCore(..., "skill.list", {});
if (skillList.type !== "skill.state" || !Array.isArray(skillList.payload.capabilities)) throw …
const skillExplain = await callCore(..., "skill.explain", { skill_id: "not-a-real-skill" });
if (!skillExplain.type || String(skillExplain.type) === "error") throw …
```

两条性质：空数据目录答**空列表**（不是错误），**未知技能是被回答的、不是被拒绝的**（「没有登记过」是最
有用的答复，不是输入错误）。

## 3. 验证

```
$ uv run python scripts/e2e_ui.py
   UI_E2E_OK
shell ui e2e passed 33 step(s)        # 32 -> 33，多的就是这一步
SHELL_UI_E2E_OK
```

**灵敏度控制（否则这一步可能什么都没验）**：把 `skill_id` 换成非法的 `"BAD ID"`：

```
UI_E2E_FAIL Error: an unknown skill must be answered, not refused:
  {"v":1,…,"type":"error",…}
SHELL_UI_E2E_FAILED
```

**它真的会因为「被拒绝」而红**，所以这条断言不是空转。恢复后 33 步通过。

## 4. 边界

- **skills 只覆盖了「读」的两个命令**：`skill.enable` / `skill.disable` / `skill.competence` **仍未在任何
  旅程里被真实 Core 调用**。
- **这道门仍然只覆盖两类调用**：`getAttribute` 这类**同形异义**的必须靠类型感知，本片选择**不做**，
  并把理由写下来——**不是遗漏，是取舍**。
- **`inner_space` 的抖动仍未解释**。
- **`ui.e2e.mjs` 又长了一步**：这条旅程已经承担了很多互不相关的检查（日记、技能、求助…），**它正在变成
  「什么都验一点」的旅程**。下一次再加东西前应该考虑分成多片。
- 没有安装包/签名/干净机/真模型。