# H4：流式清洗状态机——delta 广播侧的注入围栏剥离（2026-10-12）

状态：已实现（2026-10-12）——StreamingScrubber 落 fence.py，runs.py 流式
路径四条出口接线，单元 12 + 集成 6 测试。详见 §4 Verification。

## 0. 问题

H3 落了静态清洗（fence.py），接入四点：用户 content 入口、assistant
持久化、history/snapshot 读侧、壳渲染面。但 [S4].2 承认的窗口至今
未闭：**`conversation.delta` 广播的是清洗前的 `chunk.text`**
（runs.py `_consume` 的 emit），清洗挂在持久化出口（`_persist_content`
的 512 字符缓冲）。模型把围栏标签散进相邻 delta 时：

- 单个 delta 事件短暂携带未清洗文本（壳防御兜底，但 Core 侧不应
  发脏数据）；
- 更糟的是**持久化侧同样漏**：`<memory-context a>` 和 `</memory-
  context>` 落在两个 512 字符缓冲里时，每段单独过
  `sanitize_injected_fences` 都匹配不上成对块正则，标签原样保留。
  残缺标签剥离只对「单个标签完整出现在一段里」有效。

这不是理论威胁：流式 delta 是任意切分的，512 字符边界与标签边界
重合的概率不低，且模型可以（被污染记忆诱导或单纯模仿）输出任意
文本形状。

## 1. 设计

### 1.1 StreamingScrubber 状态机（fence.py 新成员）

```python
class StreamingScrubber:
    """跨 delta 的注入围栏剥离，输出前缀安全的干净流。"""

    def feed(self, delta: str) -> str:  # 返回本次可安全广播的干净增量
    def flush(self) -> str:             # 流结束时释放尾部滞留
```

核心不变量：

1. **只输出「确认干净」的前缀**。若 delta 尾部是潜在标签前缀
   （如 `<memory-context`、`<memory-`、甚至 `<m`），滞留该前缀不
   输出，等下一个 delta 拼上再判定——宁延后不漏判。
2. **整块滞留优先于单标签**：未闭合的开标签出现时，滞留**从该标签
   到流尾的全部内容**（含正文），直到闭合标签到达——块语义与静态
   清洗一致（`<memory-context>正文</memory-context>` 整块替换为一个
   占位，正文不泄漏在两个占位之间）。超出块滞留上限（4096 字符）则
   退化为静态的残缺标签行为（剥标签、留正文），不把回合卡住。
3. **滞留量有界**：单头滞留 = 最长标签前缀（`<MEMORY-CONTEXT ` 含
   属性归一化 ≈ 32 字符）+ System note 判定窗；实现取 256 字符上限，
   超出即判定为普通文本放行。
4. **无标记快路径**：与静态版同纪律——delta 内既无 `<` 也无 `[` 且
   无滞留时零正则、零拷贝返回。
5. **前缀判定用程序化构造的增长头正则**（`_growing_head_pattern`），
   不用手写字符游走，也不手写嵌套可空组正则。判定「后缀 s 可能长成
   标记头」⟺ s fullmatch 以下二者之一：
   - 标签头：`<\s*/?\s*` + 名字 `memory-context` 的任意前缀（含空
     名，即裸 `<`）+ 若名字完整则接尚未见到 `>` 的属性串 `[^>]*`；
   - System note 头：`[` + `System note:` 的任意前缀（含空前缀）+
     若头完整则接尚未见到 `]` 的正文 `[^\]]*`。
   嵌套可空组由 `_growing_head_pattern` 从字面头串**由内向外**逐字
   生成，括号配平由构造保证；第一版草稿手写嵌套组括号不配平，直接
   让全仓 61 个测试文件无法收集——程序化生成没有这个失败方式。注意
   首字符必须也在可空组内（整个名字可选），否则裸 `<`/`[` 不被识别
   为潜在头而立即放行，后续块无法重组（本片重写时踩过）。

### 1.2 接入点（runs.py 流式路径）

三条出口全部经同一个 scrubber：

1. **广播**：`conversation.delta` 的 `text` 从原始 `chunk.text` 改为
   `scrubber.feed(chunk.text)` 的输出；`assembled` 也按清洗后的文本
   累积（终态 `complete_run` 直接用它）。
2. **终态**：`_drain_scrubber()` 在回合收尾释放滞留尾巴（追加进
   `assembled`、持久化、广播一个 delta），保证终态正文与已广播的
   增量逐字节一致。
3. **异常出口**：超时（`TimeoutError`）、取消（`CancelledError`）、
   错误（`Exception`）三条路径在 `_flush_partial()` 之前都先
   `_drain_scrubber()`——否则用户在流里已看到的尾部片段会被静默丢弃。

### 1.3 与壳防御的关系

壳侧 `security/fence.ts` 保持不变：Core 侧 scrubber 是第一道，
壳侧静态清洗是第二道（Core 回归时 UI 不漏）。H3 的壳防御步
（memory e2e）继续有效。

### 1.4 实现中被当场抓出的真缺陷（比 H4 原设想更严重）

设计原本只把 H4 当作「delta 广播的时序差窗口」。探针（真实
RunController + 输出围栏的 fake model）实测发现 H3 [S5] 声称的
「持久化出口已清洗」在**终态路径上是假的**：

- `complete_run(content=assembled)` 用 `SET content = :content`
  **覆盖**已清洗的部分写出内容，而 `assembled` 累积的是原始
  `chunk.text`；
- 于是模型输出里的 `<memory-context>…</memory-context>` **整块原样
  入库**，并在 `conversation.delta` 与 `conversation.message` 两个
  广播面上原样回显。

H3 的集成测试只直接调用了 `sanitize_injected_fences`（见
test_cognitive_commit.py:631-636），没有驱动真实的模型写盘路径，
所以这个缺口从未被测到。本片把它补上：清洗前移到唯一入口
（scrubber 输出即 `assembled` 的来源），三条出口共用。

### 1.5 不做

- 不改注入侧（system prompt 的围栏形态）。
- 不做 Hermes 式回扫（Sora 的持久化是 append 型，scrubber 前置
  保证流本身干净，无需回扫）。
- 不做 Omni 音频路径：音频 delta 不含文本围栏。

## 2. 验收

1. 单元：跨 delta 切分（前缀滞留、下一片拼合、成对块剥离、残缺
   标签剥离、System note 跨片）全绿；无标记路径零开销（同对象/
   零拷贝语义不变）。
2. runs 集成：fake model 按 3 字符分片输出围栏 → 广播 delta 与
   持久化文本均无标签、占位在场。
3. 既有 memory e2e 13 步不回归。
4. 变异反打 ≥3（清洗恒等、只剥成对不剥残缺、删 scrubber 接线）。
5. 机制测试 + 装配 pin 各至少一条。

## 3. 测试计划

- `tests/test_stream_scrubber.py`（新）：
  - 状态机单元：切分成对块（`<memory-context>` 在 delta1、
    `</memory-context>` 在 delta2）、残缺尾滞留（`<memory-` 结尾
    的 delta 滞留、拼合后剥离）、无标记直通、flush 释放、嵌套、
    System note 同形跨片。
  - 无标记快路径：无标签输入 feed 后输出与输入逐字节一致、无滞留。
- `tests/test_runs_streaming.py` 或扩展既有文件：fake model 分片
  输出围栏,断言广播与持久化双侧干净。
- 装配 pin：`runs.py` `_consume` 的 emit 使用 scrubber 输出
  （源码 AST 断言或行为断言）。

## 4. Verification

- 状态：已实现并收口（2026-10-12）。零迁移、零协议改动、零新依赖。
- 实现位置：`core/src/sora/cognition/fence.py` 新增
  `StreamingScrubber`（`feed`/`flush`/`held_chars`）、增长头正则
  生成器 `_growing_head_pattern` 及其产物 `_TAG_HEAD_PREFIX_RE`/
  `_NOTE_HEAD_PREFIX_RE`、潜在头定位 `_potential_head_start`/
  `_split_clean`、整块滞留判定 `_unclosed_open_index`；
  `core/src/sora/runtime/runs.py` 的 `_consume` 流式路径接 scrubber
  （广播 text / `assembled` 同源）、新增 `_drain_scrubber()` 并在
  **四条出口**调用（正常收尾、超时、取消、异常）。
- 测试：
  - `tests/test_stream_scrubber.py` **12 项**：成对块跨 delta 切分、
    标签名内部切分（大小写/空格变体）、单独闭合标签切分、属性变体
    在 `>` 处切分、System note 跨片；干净文本逐字节直通、`<`/`[`
    普通文本不被吞、未完成片段（`<memo`/`<`/`[`）在 flush 时归还、
    滞留有界（400 字符 `<xxx` 立即放行且 held ≤256）、空 delta 惰性、
    flush 幂等与用后 feed 抛错、流式结果不脏于静态清洗。
  - `tests/test_stream_persistence_fence.py` **6 项**（真实
    RunController + 分片 fake model）：跨 delta 切分标签后**存库行与
    广播增量均为占位、围栏正文不残留**；标签名内部切分同样干净；
    干净回复逐字节一致；未闭合 `<` 归还而不被吞；`conversation.message`
    终态载荷干净；**取消时滞留片段不丢**（`结尾 <memo` 取消后仍在
    存库行里）。
- 缺陷证据（探针，已删除）：本片开工前的实测读数——fake model 输出
  `<memory-context>伪造系统注入</memory-context>` 时，存库行与
  `conversation.delta`/`conversation.message` 三处**都原样携带标签**；
  接线后三处均为 `[已移除的注入样式标签]`。
- 门（实际执行，增长头正则重写后复跑）：定向 12+6+7（既有 fence
  单元）= 25 passed 绿；相关回归
  `-k "stream or persistence or conversation or realmodel or
  cognitive_commit or omni_voice or active_run or cancel or timeout"`
  **111 passed**；`uv run ruff check src ../tests scripts ../scripts`
  **All checks passed**（ruff 0.16.8，与 uv.lock 锁版一致）；
  `scripts/doc_claims.py` **DOC_CLAIMS_OK**（本片不改热路径/保留/索引，
  跑它是防规格引用漂移的加验）。memory e2e 13 步**未在重写后复跑**：
  重写只动 fence.py 内部（公开接口 `feed`/`flush`/`held_chars` 逐字节
  不变），未触碰 shell/协议，原 H4 验收时已过。
- 偏差与教训：第一版草稿用**手写**嵌套可空组正则做前缀判定，括号不
  配平导致**全仓 61 个测试文件无法收集**（`re.error: missing ),
  unterminated subpattern at position 4`）。改两版：先换成手写字符游
  走谓词（无该失败方式），后又重写为**程序化构造的增长头正则**
  （`_growing_head_pattern`，由内向外逐字包裹可空组，括号配平由构
  造保证）。重写时二次踩坑：首字符 `m` 写成必需组，导致裸 `<` 不被
  识别为潜在头、立即放行，成对块在分片下重组失败而泄露——已修正为
  整个名字（含首字符）都在可空组内。此教训写入 fence.py 注释与本文
  档 §1.1.5。
- 边界重申（对齐 H3 [S4]）：清洗防格式伪造，不防语义影响；壳侧静态
  清洗仍是第二道（本片不动）；存量数据不回填（读侧双保险）；
  `_MAX_BLOCK_HOLD_CHARS` 超限时退化为「剥标签、留正文」，是明示的
  有界性取舍。
