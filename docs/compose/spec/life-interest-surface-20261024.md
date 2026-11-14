---
feature: life-interest-surface
status: 已实现并复测（P-156，P-155 账本的第一条 gap 关掉）
updated: 2026-10-24
---

# P-156：她的兴趣可以记下来

## 1. 缺的是什么

生活卡一直**显示**她的兴趣 ✓（life.interests ✓），life.interest.add 也一直在协议里 ✓、Core 带校验 ✓
（label 非空 ✓、kind 属于闭集 hobby / work / taste / routine ✓）——但**壳里没有调用者** ✗：
人只看得见、加不了 ✗。这是 P-155 账本里 6 条 gap 的第一条被关掉 ✓。

## 2. 这一片做了什么

- 兴趣行旁边一个「＋给她记一个」✓ → 输入 + 类别下拉（**Core 的四个 kind** ✓，不发明第五套词 ✓）+
  「记下」/「先不」✓；
- 命令 `life.interest.add {label, kind}` ✓、成功后用**回复里的 life** 更新卡片 ✓（不自改内存 ✗）；
- 空 label 本地拒绝 ✓（「给她记一个具体的词」✓），**Core 的拒绝句子照原样显示** ✓；
- **入口在自己的行里** ✓（见 §3 ✓）。

## 3. e2e 抓到的一个真 bug（第一版）

第一版把「＋给她记一个」放进了**兴趣那一行** ✓，而那一行只在 life.interests.length 时渲染 ✗——
于是**想加第一条兴趣的人，正好看不见入口** ✗。静态测试看不出来 ✓（字符串都在 ✓），
`e2e_busy` 一点就超时 ✓（locator 等不到 ✓）。修法 ✓：入口移到**独立的一行** ✓
（data-testid="life-interests-add" ✓），并加一条静态断言**固定这个位置** ✓。

## 4. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_life_interest_surface.py ../tests/test_shell_command_names.py -q
8 passed          # 四个 testid + 命令 / kind 是闭集 / 入口不在条件行里 / 空 label 与 Core 句子 / 旅程

$ cd core && uv run python scripts/e2e_busy.py
PASS  an interest can be recorded from the card
busy e2e passed 10 step(s) / SHELL_BUSY_E2E_OK      (9 -> 10)

$ cd shell && pnpm lint && pnpm build
exit=0
```

**负对照**：把入口那一行的 testid 改回 life-interests ✓（等于放回条件行 ✓）→
`test_the_entrance_is_not_inside_the_conditional_row` 当场红 ✓；还原后 8 passed ✓。

## 5. 账本同步（P-155）

- life.interest.add **离开 gap** ✓——测试的「过期声明」检查要求它消失 ✓，它消失了 ✓；
- **culture.meme.add 改判** ✓：原来记成 gap 是**判错了** ✓——它的入口是**对话** ✓（「记住这个梗：……」✓），
  卡片只负责把梗列出来 ✓；给一个按钮会造出第二条声明路径 ✗。现在它归 NO_UI_BY_CONVERSATION ✓。
- gap 从 6 条降到 **4 条** ✓（只剩 voice.omni.* ✓），文档里的数字与代码一致 ✓。

## 6. 边界（这一片**没有**证明的）

- **只做了「加」** ✓：没有「改」也没有「删」✗（Core 没有改/删兴趣的命令 ✓，那是另一件事 ✓）；
- **kind 的四个词是 Core 的** ✓，但**界面上没有解释它们** ✓（只有「爱好/工作/口味/习惯」四个标签 ✓）；
- **没有「重复兴趣」的处理** ✓：同一个词加两次会得到两行 ✓（Core 的 add 不查重 ✓）——**这是产品判断** ✗，
  这一片没有替它决定 ✓；
- **移动端**：这一行在 390px 下会换行 ✓，56px 卡上限内可滚动 ✓，但**没有实测** ✗；
- **没有真机目视** ✗。

## 7. 来源

- 命令与校验：core/src/sora/ipc/handlers/life.py（life_interest_add ✓）、
  core/src/sora/presence/companion_life.py（add_interest ✓、INTEREST_KINDS ✓）
- 存根：shell/src/components/CompanionLifeCard.vue（life-interests-add ✓）、shell/e2e/busy.e2e.mjs ✓
- 账本：docs/compose/spec/command-surface-inventory-20261024.md ✓
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-156
