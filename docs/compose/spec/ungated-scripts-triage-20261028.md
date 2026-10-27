---
feature: 把「未进门」的 40 个脚本一次判清：按脚本自己的判定能力分类
status: done（分类完成；补进门 1 个，其余逐个给出理由）
updated: 2026-10-28
---

# P-306 40 个未进门脚本，一次判清

## 1. 方法（上一片验证过的那种）

P-304 我用文本 grep 判断覆盖面，两次都错。P-305 用**结构化对撞**（注册表 `script=` 字段 vs
文件系统）一次就对。这一片沿用后者，并把判据再收紧一层：

> 一个脚本**能不能进门**，看它自己：有没有 `*_OK` 判定标记、有没有非零退出路径。

两条都是脚本源代码里的字符串与 `raise SystemExit(非0)`，不是我的猜测。

## 2. 分类结果

注册表成员 **43**，`core/scripts/` 共 **83** 个脚本 → **未注册 40 个**。按上述判据：

| 类别 | 数量 | 判据 |
|---|---|---|
| **能判定**（有 `*_OK` + 非零退出） | **14** | 可作门禁成员 |
| **不能判定**（只产出读数/报告） | 26 | **正确地**不进性能门禁 |

### 2.1 能判定的 14 个，逐个判

| 脚本 | 判定 | 理由 |
|---|---|---|
| `perf_all.py` | **不进门** | 它就是门本身 |
| `eval_all.py` | **不进门** | 统一评测入口，被 `eval_*` 各自覆盖 |
| `verify_tree.py` | **不进门** | 它是另一道总门的入口 |
| `freeze_smoke.py` | **已另有门** | `perf_all` 有 `frozen-smoke` 成员（不同文件），冻结包另有 `frozen-staleness` |
| `verify_asr_provider.py` | **不进门** | 需要真实 ASR Provider（外部条件） |
| `eval_persona_dialogue.py` | **不进门** | 属评测套件，`eval_all` 聚合 |
| `eval_open_memory_quality.py` / `eval_open_embedding_retrieval.py` | **不进门** | 同上；且真实 Provider 依赖 |
| `scenario_five_year_growth.py` | **不进门** | 五年增长长场景，按需 |
| `probe_sealed_window.py` / `probe_sqlite_encryption.py` / `probe_object_read_path.py` | **不进门** | 取证探针（P-302/P-303 刚写的），产出读数不做判定 |
| `test_flakiness.py` | **不进门** | **实测跑 >10 分钟**（默认 `--runs 3` 跑整轮 pytest），不能进 `--quick` |
| `tool_reliability.py` | **不进门** | 同类：重复跑一批脚本，路线图历来是手动 `--runs 2` |
| **`acceptance_smoke.py`** | **✓ 进门** | 见 §3 |

### 2.2 不能判定的 26 个

`eval_*`（其余 6 个）、`compose_*`、`scenario_cross_day`、`soak_run`、`upgrade_drill`、
`realmodel_smoke`、`mimo_tts_eval`、`profile_hotpaths`、`loop_lag`、`diary_preview`、
`generate_protocol`、`install_hooks`、`build_progress_index`、`_vault_probe`、
`privacy_restore_drill`、`probe_*` 其余：**它们产出读数、报告或生成物，不做通过/失败判定**。
把它们塞进性能门禁只会得到「永远 OK 的一步」，那是噪声而不是护栏。

> 注意 `privacy_restore_drill.py` 是**例外中的例外**：它其实**会**报 FAIL（P-301 跑出过
> `PRIVACY_RESTORE_DRILL_FAIL`），但它当前**如实红着**（隐私库不加密）。把它进门会让
> `--quick` 永久红。**正确的做法不是让它进门，也不是把它改绿**，而是先有「已知失败」
> 这个表达方式——那是门禁框架变更，属另一片。

## 3. 这一片唯一的新成员：`acceptance_smoke.py`

它在路线图里**反复以证据形式出现**（"`acceptance_smoke.py` `ACCEPT_SMOKE_OK`"，至少 3 处），
而**每一处读数都是某人记得去跑**。

它做的事正是最该被机器守的那类：真起 Core、检查 **stdio 隔离**（READY 之前不许往 stdout 写）、
以及鉴权拒绝路径。

```
$ uv run python scripts/acceptance_smoke.py
BAD_AUTH error unauthorized
STDIO_ISOLATION_OK
ACCEPT_SMOKE_OK
elapsed_s=4
$ uv run python scripts/perf_all.py --only acceptance-smoke
[  ok  ] acceptance_smoke.py  ...  (2.9s)
PERF_ALL_OK
```

**4 秒，进 `--quick`。** 成员数 44→**45**。

## 4. 这一片真正的价值：把「未进门」从模糊变成有分类的清单

在此之前，「40 个脚本没进门」是一个**看起来很严重的数字**。判完之后它是：

- 26 个**本来就不该进**（只产出读数）；
- 13 个**有明确理由不进**（门本身 / 外部条件 / 需要长场景 / 已知红）；
- **1 个真的该进而且进了**。

**数字大不等于缺口多。** 上一轮我差点把这 40 个当成 40 个缺口。

## 5. 边界

- **`test_flakiness.py` / `tool_reliability.py` 只是「太慢」，不是「不该被验证」**：它们守的是
  抖动与脚本可靠性，按需跑意味着**仍然没人定期跑**。要让它们常态化需要一条夜间档或
  `perf_all` 的长档，**这一片没做**。
- **`privacy_restore_drill.py` 仍不在门里**（见 §2.2 的例外），它现在是「一道红着的、没人
  看的证明」。
- **「能判定」不等于「判得对」**：这一片只看了有没有 `*_OK` 与退出码，**没有**审每条判据的质量。
- **只补了 1 个成员**：其余 13 个的理由写在上表，但**没有写成测试**去防止未来误判（例如
  有人把 `verify_asr_provider` 加进门禁，不会有东西拦他）。