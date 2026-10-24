---
feature: command-surface-inventory
status: 已实现并复测（P-155 建账；P-156 关掉一条、改判一条）
updated: 2026-10-24
---

# P-155 / P-156：每条命令的归宿——有界面 / 故意没有 / 还没有入口

## 1. 缺的是什么

「能力在，入口不在」这条线一连做了九片（P-142 / P-146 / P-147 / P-148 / P-149 / P-150 /
P-152 / P-153 / P-154），每一片都是**先发现、再补**。可是**发现**一直靠人肉扫描：登记命令 168 条，
壳里引用 122 条，剩下 46 条**没人知道**是「故意没界面」还是「忘了做」。

这一片把这张表**钉进测试**（tests/test_command_surface_inventory.py）。

## 2. 四个「故意没有界面」的桶

| 桶 | 含义 | 条数 |
|---|---|---|
| NO_UI_MAINTENANCE | 运维 / CLI / 索引 / 迁移 / 诊断：本来就不该有界面 | 14 |
| NO_UI_BY_PUSH | 读的东西随 core.snapshot 推给壳，单独一条读命令对界面是多余的 | 15 |
| NO_UI_MODEL_FACING | 模型或运行时自己发起的写：人没有理由直接点 | 12 |
| NO_UI_BY_CONVERSATION | 通过**对话**声明的东西：Core 从聊天里读，没有按钮也不需要按钮 | 1 |

**总共：登记命令 168 条 · 壳里引用 122 条 · 故意没有界面：42 条 · 没有入口的能力：4 条。**

## 3. 还没有入口的 4 条（这就是待办）

| 命令 | 缺什么 |
|---|---|
| voice.omni.start | 实时语音会话没有入口：provider 配置在，会话本身点不到。需要完整设计（麦克风授权、打断、字幕），不是一轮的接线。 |
| voice.omni.close | 同上：会话能开才谈得上关。 |
| voice.omni.interrupt | 同上：打断是会话的一部分。 |
| voice.omni.send_audio | 同上：音频上行没有任何界面。 |

## 3b. P-156 动了两条（这条线第一次不是「只增不减」）

- **life.interest.add 离开 gap**：生活卡补了「＋给她记一个」入口（P-156），现在壳里引用它，
  测试的「过期声明」检查会要求它从 gap 表消失——它消失了。
- **culture.meme.add 改判**：原来记成 gap 是**判错了**。它的入口是**对话**（「记住这个梗：……」），
  卡片只负责把梗列出来；给一个按钮反而会造出第二条声明路径。现在它归 NO_UI_BY_CONVERSATION。
  ——这正是这张表的价值：**改判要写下来**，而不是悄悄消失。

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_command_surface_inventory.py -q
    3 passed          # 每条命令有归宿 / gap 都写了理由（且四条语音不会走散）/ 文档引用的数字与代码一致

这个门**核实**：

- 每条登记命令**要么在壳里出现**、**要么恰好在一个桶里**（悬空 → 红）；
- 归了类的**仍然确实没接线**（补上界面却没挪条目 → 红，声明过期）；
- 每条 gap **都必须写清缺什么**；四条语音必须**同时在**（一个设计别走散）；
- **文档里的数字与代码一致**（登记数 / gap 数 / 故意没有界面数）。

这个门**不核实**：桶里每一项的**理由文字**（那是人的判断）；也不核实「桶选得对不对」
（mood.get 归到 push 是因为快照里有 mood，但门不知道这件事）。

## 5. 边界（这一片**没有**证明的）

- **账本不是实现**：P-155 一条 gap 都没动；P-156 只关掉 life.interest.add 一条，语音那四条原样留着；
- **「push 桶」的正确性靠人读了一遍 core.snapshot**（里头确实有 mood / emotions / relationship /
  identity / reflections / working_memory / presentation），但**没有逐项自动化核对**；
- **壳的「引用」是子串匹配**：注释里提到也算——这会让「其实没有真的调用」漏过去
  （真正的调用由 test_shell_command_names 的**字面量**扫描管，两者互补）；
- **没有真机目视**。

## 6. 来源

- 生成方式：sora.ipc.server._REGISTERED_HANDLERS（168）对照 shell/src 的文本
- 存根：tests/test_command_surface_inventory.py（四个桶 + gap 表）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-155 / P-156