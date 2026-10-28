---
feature: 死代码与「只被测试调用」的生产方法——扫描 68 个候选，只确证 1 个真死
status: done（清理 1 个死方法 + 改正说谎的注释；路线图上的回放缺口已确认是有意的）
updated: 2026-10-28
---

# P-316 `shared_line` 是死代码，而 `open_bytes` 不是

## 1. 方法：找「已实现但无人调用」的生产方法

P-315 的教训是：`runs.send()` 早就返回 `user_message_id`，只是没人存它。所以这一轮扫
**「有实现、没有生产调用方」**的方法。

AST 扫 `core/src/sora` 的 861 个类方法，按「没有 `self.x(`、没有 `.x(`、也没有 `.x` 属性读取」
筛出 **68 个候选**。

## 2. 候选里有假阳性——我先验证再下结论

68 个里明显有假阳性：`create_episode` 一类是 `*_on` 变体（接连接的版本）才是真的实现，
薄包装没人用。所以我**逐个核实交叉引用**，而不是照单全收。

抽 5 个最可疑的，分别数三处的调用次数：

| 方法 | src | tests | scripts |
|---|---|---|---|
| `visible_manifest` | **0** | 2 | 0 |
| `visible_openai_tool_defs` | **0** | 11 | 0 |
| `open_bytes` | **0** | 8 | 3 |
| `tombstone` | **0** | 4 | 0 |
| `archived` | **0** | 2 | 0 |

**五个全是「生产零调用、只有测试/脚本在调」**。这是个值得记的形状。

## 3. 只确证一个真死的：`shared_line`

`inner/inner_life.py` 的 `shared_line()` 的 docstring 写着：

> A thin reader over :meth:`public_export` for the callers OUTSIDE this module
> (the IPC layer), so the two-condition rule stays in ONE place

**这个声明是假的**：IPC 层（`ipc/handlers/inner.py:147`）实际调用的是 `shared_thought()`。
`shared_line()` 在全仓库的**代码**里零调用——只有 3 处文档和 1 条测试 docstring 提到它的名字。

而且 `ipc/handlers/inner.py:134` 的注释也写着「through the store's **shared_line** reader」，
**指着一条不存在的路**。

## 4. 修法

- 删掉 `shared_line()`（9 行，含它那段自称给 IPC 用的 docstring）；
- 把 `ipc/handlers/inner.py:134` 的注释改成分实上的 `shared_thought`。

验证：`test_inner_privacy.py` + `test_inner_her_voice.py` + `test_inner_life.py` **22 passed**，
`grep shared_line` 在 `core/src` 里**归零**。

## 5. 但 `open_bytes` 不是死的——回放被明确排除在范围外

`store/objects.py:210` 的 `open_bytes()` 是**唯一能把对象读回来**的方法，生产零调用。
顺着查下去：

- 写入侧是通的：`app.py:123-150` 的 `_UtteranceAssetSink` 把她那句音频的 `object_key` 存进
  `messages.media_assets`；
- 读取侧：**壳里 `media_assets` 零引用**，`open_bytes()` 只在测试（8 次）与探针（3 次）里被调。

看起来像「语音存了却没人能播放」的大缺口。**但设计文档把它写明了**：

`utterance-ledger-plan-20261011.md:17`：

```
┌─ 第三层：呈现/回放（壳按消息流展示文字/音频/图片气泡）      ← 不在本方案
```

**回放是明确划出范围的**。所以 `open_bytes` 零生产调用是**有意的**，不是缺陷。

这一条如果不查设计文档，就会写成第四个误报。

## 6. 这一片真正的产出

1. 删掉 1 个死方法 + 1 处说谎的注释（小而确定）；
2. **一个可复用的读数**：68 个候选中，至少 5 个是「生产零调用、只在测试里」；
3. **一次成功的自我刹车**：`open_bytes` 看起来是最严重的那个，查设计文档后发现是有意排除。

## 7. 边界

- **68 个候选只核实了 5 个**：其余 63 个**没有逐个判断**是死代码、`*_on` 变体的薄包装，
  还是同样「只在测试里」的形状。**这是一份未清的清单。**
- **没有加门禁**：一条「生产代码必须调用它」的静态门会误报 `*_on` 变体、回调、协议方法，
  我把扫描留成一次性读数，而不是伪装成护栏。
- **`visible_manifest` / `visible_openai_tool_defs` / `tombstone` / `archived` 四个未判**：
  它们同样是「生产零调用 + 测试有调用」，但**我没有查它们是不是也有类似的设计说明**。
- **没有真机**。

## 5.1 又一处「检测器漏了动态调用」，以及一处真实的语义分歧

`visible_openai_tool_defs` 我先前也判成「生产零调用」，**错了**：
`runtime/runs.py:2566` 用 `getattr(self._tools, "visible_openai_tool_defs", None)` 拿它。
**字符串形式的动态取用，AST 与方法调用正则都看不见。** 加上「字符串提及也算引用」后重扫，
候选从 68 降到 **62**。

62 个里我核查了一个语义上最有意思的：`CognitionStore.tombstone()`（`cognition/store.py:224`）。

**它零调用，而墓碑全是别处直接写的**：`cognition/lifecycle.py` 有 **6 处**
`INSERT ... INTO memory_tombstones`（5 处 `OR IGNORE` + 1 处裸 INSERT）。

```python
# store.py:224 —— 零调用
INSERT INTO memory_tombstones (...) VALUES (...)
ON CONFLICT(target_id) DO UPDATE SET reason = excluded.reason   # 覆盖 reason

# lifecycle.py:267（另有 4 处同形）
INSERT OR IGNORE INTO memory_tombstones (...)                    # 保留原 reason
```

**两条路径对同一条墓碑的 reason 处理相反**：一个覆盖、一个保留。
因为写侧只有 lifecycle 那 6 处在跑，**今天的行为是「保留」**；
而那个没人调的 store 方法如果某天被接上，会开始**覆盖**已有 reason —— 
一个静默的行为改变。

**我没有动它**：删哪个、以哪个语义为准，要看「墓碑 reason 是可修订的还是首写为准」这个产品/数据判断。
本片只把它量出来并写在这里。

## 7.1 边界补充

- **62 个候选里只核了 6 个**（原 5 个 + `visible_openai_tool_defs` 的纠正），其余 **56 个未判**。
- **`CognitionStore.tombstone()` 的语义分歧已量出但未处理**：它现在是一个「接上就会改行为」的陷阱。
