---
feature: diary-record-gate
status: 已实现并复测（P-264：什么时候是记录页，现在有断言了）
updated: 2026-10-27
---

# P-264：什么时候是记录页，现在有断言了

## 1. 上一轮留下的那句话

P-263 量到 `inner-space` 里的页永远是 `written`。这一片读代码找到了原因：那条旅程把
`SORA_MODEL_PROFILE` **固定成** `openai-compatible-default`（`inner-space.e2e.mjs:100`，配本地 fixture 网关），
所以 Core 永远有一个能写散文的模型——**那条旅程里不可能出现记录页**，与产品无关。

## 2. 记录页的判定（现在是断言）

`DiaryWriter.available()`：模型为 `None` **或** profile 是 `offline-v1` → 不可写散文 → 写记录页。
`tests/test_diary_record_gate.py` 三条：

- 没有模型 → 不可写；
- **注入了模型对象但 profile 是 `offline-v1`** → 仍然不可写（只看对象不够）；
- 其它 profile → 可写。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_diary_record_gate.py -q
    3 passed

## 4. 边界

**记录页标签仍无浏览器证据**：要拿它，需要一条**零模型旅程**（把 `SORA_MODEL_PROFILE` 设为 `offline-v1`、
并且不注入 fixture 模型）；本片只证明了判定逻辑，没有新旅程；
**回包慢（>20 秒）仍未查**；移动端与视觉没做。
