# 向量检索可逆停用（陪伴型记忆走词面基础路）

日期：2026-11-17。决定：用户据外部实测判断向量化对陪伴型 AI 召回增益有限，要求暂时、
可逆地停用与向量有关的部分。上游架构：`companion-architecture-v2.md` §5 本就把
「SQLite + FTS5，无向量」定义为必须可用的基础与降级路径。

## 1. 现状核查（动手前先量）

生产里向量其实已被闸口关着，只是关得「意外」：`runs.py` 的向量通道与 `indexing.py`
都读 `config.PROVIDER_STATUS["embedding"]`，而该全局字典在启动时从未被同步成
configured（只有 vector_eval 会临时置位），恒为 disabled。与此同时 `app.py` 却按
`resolve_provider_status()` 的解析态（configured）照建 embedding 适配器——建而不用。
语义抽取因余弦下限未标定本就关闭，sqlite-vec 扩展默认关。

## 2. 改动（可逆开关）

- `config.py`：新增 `vector_retrieval_enabled()`，读配置 `SORA_VECTOR_RETRIEVAL`，
  默认关（`_truthy_env` 纪律，与 `SORA_AUTONOMY_ENABLED` 同款）；仅显式 1/true/yes/on
  才恢复。embedding 配置保留不动。ADR §3.4 开关表已登记该开关。
- `ports/status.py`：`resolve_provider_status()` 里 embedding 置 configured 增加开关
  条件。开关关闭时解析态为 disabled，`app.py` 据此不再构建 embedding 适配器，
  检索/改写/索引各向量路径随之无引擎可用。
- 不改 `PROVIDER_STATUS` 全局（零 Provider 测试断言它恒 disabled），不改 `runs.py`/
  `indexing.py` 的闸口语义，向量代码、测试、表与配置全部保留——这是「可逆」的底气。

## 3. Verification

- 新增 `tests/test_vector_retrieval_switch.py` 6 项：默认关、env 真值开、env 非真值仍关、
  配置在而开关关→disabled、开关开→configured、无配置而开关开→仍 disabled。负对照一条
  先红后绿（去掉开关条件）。端到端：未设 env 解析态 disabled，`SORA_VECTOR_RETRIEVAL=1`
  解析态 configured。
- `test_core.py` 零 Provider 断言不受影响；embedding/检索/向量 + 分层/CoreContext/
  provider_env 门禁广域合跑 **244 passed**；改动文件 ruff 全绿。
- 真实模型：解析态 embedding 由 configured 变 disabled（配置仍在）；纯词面回忆仍可用，
  问「我喜欢咖啡吗」答「嗯……我记得你说过很喜欢咖啡☕」，事实行带 pl/rt/q。
- 完整树对门面的两处对齐：`tests/test_documented_switches.py` 的「直接读环境变量」
  形状包含开关助手 `_truthy_env("SORA_...")`（本开关只在这一个调用点出现），
  ADR §3.4 表登记 `SORA_AUTONOMY_ENABLED` 与 `SORA_VECTOR_RETRIEVAL` 两行；
  `tests/test_provider_status.py` 的「配置齐全 → configured」映射把总开关置 1。
  三个文件合跑 **14 passed**。

## 4. 诚实清单

- 检索向量闸口读的 `PROVIDER_STATUS` 在生产从未被同步（潜在不一致）：设
  `SORA_VECTOR_RETRIEVAL=1` 会重建 embedding 引擎，但要让检索向量通道真正复燃，还需
  一并处理该闸口，另立切片。
- 语义抽取本就关（余弦未标定）、sqlite-vec 默认关，本片未重复处置。
- 向量表与既有向量数据保留未删（可逆、不丢数据）；开关未注册进 evaluation 目录。
- 未做干净机、签名；本片为停用而非删除，向量代码与测试原样保留。
