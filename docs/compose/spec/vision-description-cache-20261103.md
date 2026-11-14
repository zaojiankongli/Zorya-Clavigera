# 看图描述的缓存 — 2026-11-03

视觉端口每回合都要为带图片的消息调用一次看图模型。同一张图被引用多次
（同一条消息在不同回合需要重看、对方把同一张图又发了一遍）就会重复付费，
而且「她当时看到了什么」在库里没有任何记录。

## 范围

- `core/src/sora/application/conversation.py`
  - `asset_seen(object_key)`：按**内容哈希**找已经记下的观察；`object_key`
    本身就是内容哈希，所以跨消息也能命中。
  - `set_asset_seen(message_id, object_key, seen)`：把观察写回那条消息行的
    `media_assets[].seen`；只改这一个字段。
- `core/src/sora/runtime/runs.py`：`_vision_note` 先查缓存——
  - 命中：直接用记下的那句话，连字节都不读；
  - 未命中：读字节 → 描述 → 写回 `seen`（写入失败不影响本回合）；
  - 未配置视觉模型时照旧给实话，且**不写**任何缓存。
- `tests/test_vision_attachment.py`（新增 3 条）：观察写回 `seen` 且不动 `alt`、
  同一张图第二次引用不再调用模型也不再读字节、按内容哈希命中与覆盖。

## 语义

- `seen` 与 `alt` 是两件事：`alt` 是**发送方**给的说明（文件名、对方写的一句话），
  `seen` 是**她看过之后**的观察。把 `alt` 当缓存会让每一张带说明的图都被判定为
  「已经看过」，于是永远不去看图——这一片的测试固定住了这个区分。
- 缓存键是内容，不是消息：同一张照片在两条消息里只描述一次。
- 没有失效策略：换视觉模型后旧描述仍然命中（见诚实清单）。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_vision_attachment.py`
  → 17 passed（含原有的未配置／失败／纯文本分支）。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_vision_attachment.py
  ../tests/test_inbound_message_chain.py ../tests/test_asset_get.py` → 34 passed。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- 全量：`cd core && uv run pytest -q` → 4383 passed / 10 skipped；
  一条 `test_tool_reliability.py::test_watchdog_checks_are_isolated_when_run_concurrently`
  在满负载下红，单跑该文件 12 passed（同一处在本次会话里已抖动过一次，
  属计时类断言，非本片引入）。

## 诚实清单（未做项）

- 观察缓存没有版本或模型标识：换视觉模型后旧描述仍然命中，需要换模型时
  手动清 `seen`（或后续切片加 `seen_by`）。
- 只缓存第一段描述文本，不存多图的逐图对应关系：一次多张图共用同一句。
- 没有缓存容量上限：`seen` 跟着消息行走，随保留策略一起清。
