# 领域文档

工程技能理解代码库时读这里的规则。本仓的布局与技能的默认布局不同，以本文件为准。

## 开始探索之前读

1. `docs/spec/desktop-companion-revival.md` —— 产品行为，优先级最高
2. `docs/spec/companion-architecture-v2.md` —— 架构约定，ADR-01 到 ADR-09（另有 ADR-06a）全部在这一份里
3. `docs/spec/sora-overall-plan.md` —— 阶段顺序、验收，以及唯一交付状态
4. `docs/compose/spec/*.md` —— 每一片的实现记录、Verification 与限制
5. `GLOSSARY.md` —— 术语表，尚未创建

冲突时按上面的顺序取高者，与 `AGENTS.md` 的权威文档一致。

## 术语表状态

`GLOSSARY.md` 还不存在。既有文档里的词就是当前实际使用的词汇：Evidence、Assertion、Episode、Presentation、Vault、切片、门禁、Verification、门禁成员、监管启动器。写工单标题、测试名与提案例由时沿用这些词，不另造同义词。

真正需要裁定的术语由 `domain-modeling` 在解决它的时候写进 `GLOSSARY.md`，不为凑齐文件而预先创建。

## ADR 的位置

ADR 写在 `docs/spec/companion-architecture-v2.md` 的正文里，编号 ADR-01 到 ADR-09。新增 ADR 加在这一份文档，不新建 `docs/adr/`。两份 pytest 门禁会核对它：`tests/test_adr_packages.py` 核 Python 运行依赖表，`tests/test_adr_tables.py` 核表清单。

输出与既有 ADR 冲突时明确指出冲突的编号与理由，不静默覆盖。
