---
feature: 同一个坑踩了四次之后——把「这个消费点是不是在说现在」变成一道门
status: done；门本身也有过一个 bug（文本扫描），已改成 AST
updated: 2026-10-29
---

# P-341 四次同类之后，该长出一道门了

## 1. 这个坑的形状

一条心情行是**带新鲜度窗口的读数**（`mood_vocab`：12 小时，因为 `mood_state` 没有衰减路径）。
所以**读它从来不是全部工作**——消费方还必须回答一个问题：

> 它是在**描述「现在」**，还是在**记录「发生过什么」**？

四次都没问：

| 片 | 位置 | 后果 |
|---|---|---|
| P-337 | `presentation.get` | 她的脸挂着几天前的心情 |
| P-338 | `emotion.get` 的 `suggested_presentation` | 和正确的那张脸并排给出矛盾的建议 |
| P-338 | `voice.py` 的配音风格行 | 用旧心情给「此刻这句话」上色 |
| P-340 | `diary.py` | **词被写进行里**，卡片上永久显示 |

每次修的都是同样三行，每次都是**靠人一轮一轮找出来**。

## 2. 先把最后一份手写实现收进单点

`runtime/contributors.py` 用的是 `is_fresh(view.get("updated_at"))`——**同一个规则的第二份实现**。
改成 `mood_if_current(view)`。现在「什么算现在」只有一个实现，五个消费者共用。

## 3. 门：`tests/test_mood_consumers_decide.py`

扫描 `core/src/sora` 里所有 `.current_mood(` 调用点，按 **(文件, 所在函数)** 对照一张决定表：

```python
DECISIONS = {
    ("application/diary.py", "_material"):            ("current", "词被存进行里…（P-340）"),
    ("ipc/handlers/presentation.py", "presentation_get"): ("current", "这就是那张脸（P-337）"),
    ("ipc/handlers/self_model.py", "emotion_get"):    ("current", "suggested_presentation 是同一主张…"),
    ("ipc/handlers/self_model.py", "mood_get"):       ("record",  "返回存储行本身…"),
    ("ipc/handlers/system.py", "core_snapshot"):      ("record",  "诊断快照报告存储值…"),
    ("ipc/handlers/voice.py", "_tts_style_line"):     ("current", "给此刻这句话上色（P-338）"),
    ("runtime/contributors.py", "mood"):              ("current", "prompt 行只在行较新时 ship"),
}
```

三条断言：**出现未分类的调用点 → 红**；**表里的调用点消失 → 红**；**"current" 的调用点没应用
闸门 → 红**。

按 **(文件, 函数)** 而不是按文件，是因为 `self_model.py` **两种决定都有**。

## 4. 这道门自己有两个 bug（都被负对照抓出来）

### 4.1 第一个：查的是名字，不是调用

第一版检查「函数体里出现 `mood_if_current` 字样」。负对照把日记的调用拆掉后——**测试仍然通过**，
因为 `from sora.presence.mood_vocab import mood_if_current` 这行**还在**。

**我犯的正是自己一直在批评的错误：检查文本，不检查语义。** 改成沿 AST 父链判断「调用是否包在里面」。

### 4.2 第二个：按文件判，把一个正确实现判红了

改成 AST 后，`self_model.py::emotion_get` 被误报。原因是它用的是**第二种合法形状**：

```python
mood = await ctx.emotion.current_mood()          # 裸值：要原样返回给读者
"suggested_presentation": presentation_from_mood(mood_if_current(mood)),   # 只 gate 建议面
```

而我的检查要求「`current_mood` 的调用被 `mood_if_current` 包住」——**太严**。改成「函数体内同时存在
`current_mood` 与 `mood_if_current` 两个**调用**」，两种形状都接受，而**光有 import 仍不算**。

## 5. 负对照（两个都实跑过）

**A. 新增一个未分类的消费点**（临时文件 `ipc/handlers/_probe_mood_consumer.py`）：

```
AssertionError: these read the stored mood without saying whether they mean "now" or a
record: [('ipc/handlers/_probe_mood_consumer.py', 'probe')]. Add a DECISIONS entry …
FAILED
```

**B. 把日记的闸门拆掉**（保留那行 import）：

```
AssertionError: application/diary.py::_material presents her state as now but its
current_mood() call is not wrapped in mood_if_current …
FAILED
```

两个都生效；恢复后 2 passed，ruff 全绿。

## 6. 边界

- **门只管 `current_mood()` 这一个入口**：如果将来有人写出第二个读心情的方法（例如直接 SELECT），
  **这道门看不见**。
- **表里的理由是文字，不是检查**：标记 `record` 的条目只要写了理由就通过，**没有人核对这些理由是否
  仍然成立**（例如 `mood_get` 将来若被界面当成「她现在的心情」显示，表不会提醒）。
- **函数改名会让门红在「表里的调用点消失」上**——这是有意的（强制重新想一次），但也意味着一次
  无害的重命名需要顺手改表。
- **没有覆盖 `moed`/其它语言字段**：门只管 mood；`stage`（关系阶段）等其它「读当前状态」的字段
  **有同样的形状问题，但没有同等的时效规则**，本片没有扩展。
- **无真机**。