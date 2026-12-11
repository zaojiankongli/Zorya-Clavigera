---
feature: memory-page-spoken-query
status: implemented
updated: 2026-11-24
---

# 记忆页口语短查询：虚词剥离后再判二元组（2026-11-24）

## 1. 问题

记忆页搜索「我喜欢什么」时，`IndependentMemoryStore.search` 在
`core/src/sora/memory/providers/independent/store.py:876` 把查询交给
`bigram_overlap`。原判定要求至少共享两个中文二元组：

```text
我喜欢什么 -> 我喜 / 喜欢 / 欢什 / 什么
user喜欢咖啡 -> 喜欢 / 欢咖 / 咖啡
交集只有「喜欢」 -> 被丢掉
```

这条路径只经过 `sora/memory/`，不经过 `cognition/retrieval.py`，也不是查询理解那片
引入的缺陷。

## 2. 改法

`core/src/sora/memory/text.py`：

- 先复用 `sora.cognition.interpretation.strip_function_words` 去掉封闭虚词表
  `QUERY_FUNCTION_WORDS`，不新建词表；memory 与 cognition 同为 L2，import 合规。
- 用剩余内容算中文二元组。内容二元组超过 2 个时仍按 `minimum=2, ratio=0.5`；
  不超过 2 个且剩余内容恰好就是这个二元组时放宽到 `minimum=1`。
- 没有内容二元组时，只允许「剩一个实字且原查询与文本共享包含该实字的二元组」这一种
  回退，让「我爱喝啥」靠「爱喝」命中；「你叫什么」的「什么」和「我来了」的
  「发来 / 来的」不算，闲聊保持零召回。
- 没有内容二元组也没有可用实字时一律不命中：「在吗」「哦」「嗯嗯」「你好」仍为 0。
- 「食物0」这类编号查询在 bigram 路径一条也不命中，精确子串匹配仍由 store 的 exact
  路径负责；50 条「用户喜欢食物N」不会每个查询都返回满预算。

## 3. Verification

环境：`core/`，`UV_PROJECT_ENVIRONMENT=C:\sora-venv`，真实库只读复制到
`.scratch/devflow/memory-search-copy.db` 与 `.scratch/devflow/memory-search-ab.db`。
`probe-memory-search-ab.py` 在运行中把 `store.bigram_overlap` 换成旧实现，重开同一条
搜索路径，输出留在 `.scratch/devflow/memory-search-ab.log`。

命令：

```text
uv run pytest -c pytest.ini -q --tb=short ../tests/test_memory_text.py ../tests/test_memory_contract_independent.py
uv run python ../.scratch/devflow/probe-memory-search-ab.py
uv run python scripts/e2e_memory.py
```

读数：

- 相关测试 19 passed（新增 12 条 bigram 用例、2 条 provider/search 用例）。
- 全量 pytest：25 failed, 5407 passed, 115 skipped, 3 errors（31 分 06 秒）；失败清单与
  `output/gates/full-latest.log` 更新前的环境基线逐条一致，没有新增失败。
- 24 条真实问句逐条改前/改后命中数（原文见 `.scratch/devflow/memory-search-ab.log`）：

| 问句 | 改前 | 改后 |
| --- | --- | --- |
| 你叫什么 | 0 | 0 |
| 你是什么模型 | 0 | 0 |
| 我喜欢喝什么？ | 1 | 1 |
| 在吗 | 2 | 2 |
| 你不知道哈基米这个梗吗 | 1 | 1 |
| 那你知道什么是曼波吗 | 1 | 1 |
| 你怎么什么都不知道 | 1 | 1 |
| 你认识什么 | 1 | 1 |
| 你知道为什么要发图片吗 | 0 | 0 |
| 那语音呢？ | 0 | 0 |
| 那你知不知道昨天ds发生了什么 | 0 | 0 |
| 这是改底层代码了吗 | 0 | 0 |
| 你小子adhd吗 | 0 | 0 |
| 你会打王者吗 | 0 | 0 |
| 你能操控王者后台吗 | 0 | 0 |
| 知道我是谁吗 | 1 | 3 |
| 你在说什么? | 1 | 1 |
| 我问你我是谁 你跟我说奶茶? | 1 | 1 |
| 刚才那个视频里是什么画面？ | 1 | 1 |
| 你知道怎么涂唇膏了吗 | 1 | 2 |
| 晚上吃什么好呢 | 7 | 7 |
| 你不会看吗 | 1 | 1 |
| 我喜欢喝什么 | 1 | 1 |
| 你觉得我该换工作吗 | 1 | 1 |

- 16 条闲聊句改前/改后：

| 闲聊句 | 改前 | 改后 |
| --- | --- | --- |
| 在吗 | 2 | 2 |
| 哦 | 1 | 1 |
| 嗯嗯 | 0 | 0 |
| 你好 | 0 | 0 |
| 早 | 1 | 1 |
| 收到 | 0 | 0 |
| 哈哈 | 0 | 0 |
| 好的 | 0 | 0 |
| 是吗 | 0 | 0 |
| 真的假的 | 0 | 0 |
| 你怎么样 | 1 | 0 |
| 今天天气不错 | 0 | 0 |
| 刚才那个视频 | 2 | 1 |
| 晚安 | 0 | 0 |
| 我来了 | 0 | 0 |
| 你忙吗 | 0 | 0 |

硬约束核对：

- `bigram_overlap("我喜欢什么", "user喜欢咖啡") is True`。
- `bigram_overlap("我爱喝啥", "user爱喝咖啡") is True`。
- `bigram_overlap("在吗" / "哦" / "嗯嗯" / "你好", 任意文本) is False`。
- `sum(bigram_overlap("食物0", f"用户喜欢食物{i}") for i in range(50)) == 0`。
- provider 级：`recall("我喜欢什么")` 命中，`recall("在吗"/"哦"/"嗯嗯"/"你好")` 都 0；
  50 条事实只取精确一条。

真实库里旧情节仍然是批次头原文，所以「在吗」「哦」对旧情节的 2/1 命中不是本次放宽
引入的：改前就是这样，改后数值未变；新写入已由 2026-11-21 那片去掉批次头。

`uv run python scripts/e2e_memory.py` 未取得 `MEMORY_UI_E2E_OK`：
shell 启动 Core 时 `startup exited: 107`，`Cannot read '...\core\.venv\pyvenv.cfg'`；项目
目录的 ACL 被沙箱改过，不改 ACL 的前提下 E2E 环境无法启动。失败输出留在
`.scratch/devflow/e2e-memory-attempt.log`。

## 4. 未做

- 不改真实库；所有读数来自只读复制。
- 旧库里的批次头情节没有被重写；其导致的泛化命中仍在，但不在本次改动范围内。
- 语义召回门槛仍沿用 2026-11-21 的「字面证据唯一放行」。
