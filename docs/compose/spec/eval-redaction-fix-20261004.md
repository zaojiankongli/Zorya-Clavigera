# 评测脱敏缺陷：让 3 个验收门从假失败变真通过（2026-10-04）

**这不是一片功能切片。** 它修的是一个一直存在、并且伪装成"检索质量问题"的
**评测工具缺陷**。六个切片都写了"属接手前既有问题，本片不代为修复"——
那句话每次都成立，但每一次都跳过了同一个一行修复。

## [S1] Problem

全量测试里 3 条失败，报告都是：

```text
FAIL c1-memory-retrieval-quality: 8 passed, 0 failed, 0 skipped
     detail: expected 15 cases, parsed 8
```

"8 passed, 0 failed" 本身就是线索：**检索质量是满分的**。
失败的是"只有 8 条被解析出来"，而数据集 `evals/memory_retrieval_cn_v1.json`
（version 11，spec 声明的 `expected_cases=15`、`dataset_case_count=15`）
里躺着整整 15 条 `cases`。所以**不是数据缺了，是解析器只看见 8 条**。

手工跑脚本（仓库根）时输出是 `MEMORY_QUALITY_OK 15/15`。
换句话说：**能力一直达标，门一直报错。**

## [S2] Root cause：脱敏把证据毁掉了

`evaluation._redact()` 的做法是：把环境里名字含
`KEY|TOKEN|SECRET|PASSWORD` 的变量值，**逐字面量替换**掉（原文、URL 编码、
base64、urlsafe-base64 四种形态）。

本机环境里有这么一行：

```text
CODEBUDDY_API_KEY_HELPER_DISABLED=1
```

这是一个**布尔开关**，但名字里有 `KEY`。于是脱敏器认为密钥是 `"1"`，
把报告里**每一个字面量 `1`** 换成 `[REDACTED]`。

```text
PASS  RET-01  ...  →  PASS  RET-0[REDACTED]  ...
PASS  RET-10  ...  →  PASS  RET-1[REDACTED]  ...
PASS  RET-11  ...  →  PASS  RET-1[REDACTED]  ...
```

解析器的正则是 `^(PASS|FAIL)\s+(RET-\d+)\s+(.*)$`。
`RET-0[REDACTED]` 里 `RET-` 后面是数字 `0`，然后要求 `\s`——
实际下一个字符是 `[`，**不匹配，该行被整行丢弃**。

而 `RET-02`…`RET-09`（编号里没有 `1`）完好无损：

> **8 条。** 一个字符的开关，精确地杀掉了编号里含 `1` 的 7 条用例。

三条失败测试（`c1-memory-retrieval-quality`、`c1-open-memory-retrieval-quality`、
`c1-runtime-memory-lifecycle`）**共用这一个根因**，所以修一处，三条同时转绿。

## [S3] Fix

加一个长度下限：只有 **≥ 8 字符**的值才参与字面量替换。

```python
_MIN_REDACT_LEN = 8
```

**权衡是明写的，不是藏起来的**：

- **代价**：短于 8 字符的凭据不再在报告里被遮蔽。
- **理由**：这个长度的值不是可用凭据；报告是本地产物，写在本来就持有该值的
  进程旁边；而且长度 1 的值**必然**是破坏性的——它无法被遮蔽而不把报告里
  每个该字符都删掉。
- 如果将来真的出现短的合法密钥，应当**调高**这个下限，而不是调低。

本机其余五个真实密钥（长度 24/30/32/43/51）仍然正常遮蔽，四种编码形态都测了。

## [S4] Files

- `core/src/sora/evaluation.py`：`_MIN_REDACT_LEN` + 长度门槛（含权衡说明）；
- `tests/test_eval_redaction.py`（新，7 条）。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `run_evaluations(selected=('c1-memory-retrieval-quality',))` | 修复前 **FAIL / parsed 8** → 修复后 **PASS / 15 passed, 0 failed** |
| `c1-open-memory-retrieval-quality` / `c1-runtime-memory-lifecycle` / `c3-shared-project-lifecycle` | **PASS**（36 / 5 / 13）；`c1-open-memory-retrieval-provider` **SKIP**（无真 Provider，符合预期） |
| 原 3 条失败测试 | **3 passed** |
| `test_eval_redaction.py` | **7 passed**：布尔开关不再污染报告；真密钥仍被遮蔽且**其两侧的 case id 不受牵连**；`1/0/true/ab/on` 全部跳过；四种编码形态各遮蔽一次；只有 secret 命名的变量参与；空值跳过；**端到端：带污染环境解析仍是 15 条** |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| 全量 `uv run pytest -q` | 见下方补记 |

## [S8] 我在这件事上做错的地方（必须记录）

**前六个切片，每一份的 §S8 都写着"C1 评测的 `expected 15 cases, parsed 8`
是接手前既有的问题"。** 每次我都用 stash 对照证明了"撤掉我的改动后同样失败"，
然后就翻篇了。

那个对照是对的，但我的**推论是错的**。"在我之前就坏"不等于"不该我修"或
"不值得查"。我把它当成了一个归属问题，而它其实是一个**待查的缺陷**——
而且"8 passed, 0 failed"这个细节从一开始就在输出里，是我自己读过去了。

代价：3 个验收门**红灯了 6 个切片**，每一个都在说"这里有问题"，
而我把它们当成了背景噪声。

**教训：「在我之前就坏」是关于时间的事实，不是关于责任的结论。**
一个持续失败的门应该被当作待办，而不是当作既有环境。

## [S9] Limitations / not accepted

- **短于 8 字符的真实密钥不再遮蔽**（见 §S3 的明写权衡）。
- 脱敏仍然是**字面量替换**：一个长密钥若恰好是另一个更长 token 的子串，
  仍可能连带替换。这是"宁可多遮"的偏保守方向，本片不收窄。
- 评测脚本仍需从仓库根解释 `script_path`；`cwd=CORE_ROOT` 目前无害，
  但若将来某脚本需要相对仓库根的资源，会再次成为陷阱。
- 真 Provider 相关的 `c1-open-memory-retrieval-provider` 仍 SKIP（需凭据）。
