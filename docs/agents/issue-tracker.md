# Issue tracker：仓库内的 markdown 文件

本仓没有远端（`git remote -v` 为空），待办与工单以 markdown 文件留在仓库里。

## 三个位置的分工

| 位置 | 存什么 | 维护方式 |
|---|---|---|
| `.scratch/<feature>/` | 还没做的事：规格、工单、正在推进的 feature | 随工作推进增删 |
| `docs/spec/sora-overall-plan.md` | 交付状态与阶段验收 | 唯一来源，别处只放链接 |
| `docs/compose/spec/<slice>-<date>.md` | 每一片实现完成后的范围、Verification 与限制 | 随提交写入 |

`.scratch/` 只放「还没做的事」。一件工作完成后，结论写进切片文档，状态写回路线图，对应的工单文件删除。任何情况下都不在 `.scratch/` 里维护第二份交付状态。

## 约定

- 一个 feature 一个目录：`.scratch/<feature-slug>/`
- 规格是 `.scratch/<feature-slug>/spec.md`
- 工单一文件一条：`.scratch/<feature-slug>/issues/<NN>-<slug>.md`，从 `01` 编号，不写合并的大文件
- 每个工单文件顶部一行 `Status:`，取值见 `triage-labels.md`
- 讨论与补充追加到文件末尾的 `## Comments` 标题下

## 技能说「发布到 issue tracker」时

在 `.scratch/<feature-slug>/` 下新建文件，目录不存在就创建。

## 技能说「取出某张工单」时

直接读那个路径，用户通常会把路径或编号给你。

## Wayfinding 操作

- **map**：`.scratch/<effort>/map.md`，正文是 Destination / Notes / Decisions so far / Not yet specified / Out of scope 五段
- **子工单**：`.scratch/<effort>/issues/NN-<slug>.md`，从 `01` 编号，正文写问题；顶部 `Type:` 记录类型（research / prototype / grilling / task），`Status:` 记录 claimed / resolved
- **阻塞**：顶部 `Blocked by: NN, NN`；所列文件全部 resolved 才算解锁
- **前沿**：`.scratch/<effort>/issues/` 里 open、未阻塞、未认领的文件，按编号从小到大
- **认领**：动手之前把 `Status:` 改成 claimed 并保存
- **解决**：在 `## Answer` 标题下追加答案，`Status:` 改成 resolved，然后往 `map.md` 的 Decisions so far 追加一行摘要加链接
