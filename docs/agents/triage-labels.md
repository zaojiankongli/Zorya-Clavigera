# Triage 标签

本仓的 tracker 是仓库内 markdown，没有标签字段，工单文件顶部的 `Status:` 行承担同样的作用。五个角色沿用默认字符串。

| 角色 | `Status:` 取值 | 含义 |
| --- | --- | --- |
| `needs-triage` | `needs-triage` | 需要人先判断这条要不要做 |
| `needs-info` | `needs-info` | 等提出者补信息 |
| `ready-for-agent` | `ready-for-agent` | 已经写清，交给 agent 执行 |
| `ready-for-human` | `ready-for-human` | 必须人来做 |
| `wontfix` | `wontfix` | 决定不做 |

技能提到某个角色时，用本表右列的字面量。`to-tickets` 产出的工单本身就是 `ready-for-agent`，不需要再过 triage。
