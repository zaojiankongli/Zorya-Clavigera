---
feature: diary-write-tested
status: 已实现并复测（P-245：`diary.write` 现在真的被调用过一次）
updated: 2026-10-27
---

# P-245：`diary.write` 现在真的被调用过一次

## 1. 缺的是什么（P-244 自己写下的洞）

P-244 把命令与按钮都接上了，但**没有一条测试真的调用它**——我在那一轮的边界里明写了这一点。
一个「已实现但没有被调用过」的命令，和「没实现」在证据上是同一件事。

## 2. 这一片做了什么

`tests/test_diary_write_command.py`（3 条）：

- **离线时它写的是记录页**：`written is True`、`kind == "record"`、内容以「今天记下的事：」开头；
- **一天只写一次**：第二次调用回来 `written is False`（一天一篇是 schema 的预算，不是调用方的承诺）；
- **没有 writer 时**：返回 `unavailable`，而不是 `internal_error`。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_diary_write_command.py -q
    3 passed

## 4. 边界（这一片**没有**证明的）

- **仍然没有浏览器证据**：按钮与卡片渲染没有旅程覆盖（P-244 的边界没变，`diary-write-now` 仍是 `STATIC_ONLY`）；
- **只测了离线路径**：有模型时的「她写的一页」这条路径没有单测；
- **没有测时间边界**：跨本地日的那一刻（`day_of`）没有覆盖；
- 移动端与视觉没做。