---
feature: c3-episode-shared-history
status: locally-verified
updated: 2026-09-22
implementation-baseline: 1242d86
implementation-state: uncommitted-worktree
---

# 11.3：Episode 与多视角评价形成共同历史

## 交付范围

本片落实[唯一路线图 11.3](../../spec/sora-overall-plan.md#execution-queue)：
一次共同故事从原始 Evidence 建立可继续、可关闭的 Episode，Appraisal 以追加方式保存
自我、用户和关系三个视角，遗忘来源时关闭相关经历与评价，创作内容不写成用户现实事实。

实现已在 `1242d86` 之后的工作区中，尚未形成新提交。2026-09-22 核对时测试是通过的；
本次把路线图从「待实施」改为本地切片已验证，并收口迁移名单。这不是完整 C2-C5 验收。

| 11.3 验收项 | 已接通行为与实现入口 |
|---|---|
| 跨日重启仍能追溯原始事实、当时理解和后来修正 | [episode.py](../../../core/src/sora/cognition/episode.py) 以 `activity_id` 找回未关闭经历，`continue_episode_on` 追加证据而不是新建匿名单元；[runs.py](../../../core/src/sora/runtime/runs.py) 在共同故事回合里继续同一经历 |
| 同一经历允许多视角，新解释不覆盖旧评价 | [emotion.py](../../../core/src/sora/cognition/emotion.py) `add_episode_appraisal` 写入 companion / user / relationship，重评通过 `supersedes_id` 追加并把旧行标为 `superseded` |
| 重读负面记忆不自动强化情绪 | `EpisodeStore.get_episode` 只读经历和仍有效的评价，不新增 `emotion_episodes` |
| 删除来源使摘要、评价和关系投影失效 | [lifecycle.py](../../../core/src/sora/cognition/lifecycle.py) 在遗忘事务里把共享来源的经历标为 `invalidated` 并墓碑化，关联 appraisal 退出 `active`；继续已失效经历被拒绝 |
| 创作内容不变成用户现实经历 | 故事触发只建 Activity 与 Episode；`user_model_facts` 不因「一起写故事」产生 likes / dislikes / name |

`0022_episode_shared_history` 只补列：`episodes.participants_json`、`activity_id`、
`subjective_summary`、`closure_state`，以及 `appraisals.episode_id`、`supersedes_id`、
`status`、`revision`。证据链接沿用已有 `episode_evidence`。

## 迁移名单

`store/db.py` 的 `MIGRATION_IDS` 是唯一有序名单。`backup.ALL_MIGRATIONS`、
跨设备迁移包的 `migrations_expected`，以及 `test_core.py` /
`test_vault_store.py` 的幂等断言都引用它。新增迁移时改这一处，并在
`apply_migrations()` 增加对应执行；不要再手抄第二份名单。

## Verification

日期：2026-09-22。环境：当前 Windows 开发机，`core/.venv` 的 Python 3.12.10，
隔离临时 SQLite，模型与语音为 offline / disabled。未调用真实 Provider。

| 检查 | 命令 / 场景 | 结果与范围 |
|---|---|---|
| Core 全量 | `uv run --project core pytest -c core/pyproject.toml -q` | 修复前 **463 passed, 2 failed**。失败仅为两份手抄迁移名单停在 `0019`，实际已应用到 `0022`。断言改为引用 `MIGRATION_IDS` 后，两个定向用例通过；全量在修复前已覆盖 `tests/test_episode_shared_history.py` 的 7 项 |
| 定向复跑 | 同上，只跑 `test_migration_idempotent` 与 `test_migrations_idempotent` | **2 passed** |
| Core lint | `uv run --project core --directory core ruff check src ../tests` | 通过 |
| 启动/鉴权烟测 | `uv run --project core --directory core python scripts/acceptance_smoke.py` | `ACCEPT_SMOKE_OK`，core `0.1.1`，六类 Provider disabled |

在仓库根目录直接 `uv run pytest` 时，配置根不是 `core`，`asyncio_mode = auto` 不生效，
约 189 个异步测试会被误报。那不是产品失败。

未重新验证真实 Chat/ASR/TTS、冻结包、干净 Windows、生产签名、真实双机或长期试用。
未跑壳的 `pnpm build`。

## 限制与后续

- 本片是共同故事这一条纵向，不是完整 Memory / Appraisal 契约。没有独立的 Link 类型，
  没有用户可看的「当时理解 / 后来修正」界面，也没有把关系投影重算做成通用图。
- 「跨日」测试用同一数据库的新读取证明经历还在，不是经过真实睡眠、重启或日期边界的试用。
- 重读不新增情绪事件，不代表所有召回路径都不会间接强化情绪。
- 遗忘关闭的是共享同一条消息来源的经历和评价；其他 owner 的全域来源传播仍未完成。
- 下一片记录见 [11.4 未验收](c4-retrieval-index.md)。影子重建、trace 和意图已接通；
  语义样本失败，不要进入 11.5，也不要再把 `rebuild_index` 说成只递增 generation。
