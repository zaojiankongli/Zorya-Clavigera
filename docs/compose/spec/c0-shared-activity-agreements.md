---
feature: c0-shared-activity-agreements
status: delivered
updated: 2026-09-17
branch: c0-activity
commits: 0b056b629943e64baec4fe77fdeef3ce611d8ed4..HEAD
---

# C0：共同活动（共写故事）+ 关系约定

## Report

**What was built** —
- 迁移 **0007_activity_agreements**：shared_projects / artifacts / contributions / questions / relationship_agreements
- 共写故事：版本递增、双方贡献、暂停/恢复、未决问题
- 关系约定：active/supersede，注入系统提示
- 对话规则：「一起写/共写/写个故事…」自动建/续项目
- WS：project.* / agreement.*

**Verification** — ruff PASS；pytest **69** PASS。

## [S1] Problem

C0 要求「一项完整共同活动：例如共写故事，含版本、双方贡献、未决问题」以及「关系约定能影响后续决策」。当前只有断言/工具，没有共享项目与约定对象。

## [S2] Design

### 迁移 0007

| 表 | 用途 |
|---|---|
| `shared_projects` | id, title, status(active/paused/done), current_version, created/updated |
| `project_artifacts` | project_id, version, content, author(user/companion), created_at |
| `project_contributions` | contribution log |
| `project_questions` | 未决问题 |
| `relationship_agreements` | text, status(active/superseded), source, created_at |

### 服务

- `create_story(title)` / `append_contribution(project_id, author, text)` → bump version + artifact
- `pause/resume`、`open_questions`
- `propose_agreement` / `supersede_agreement` / `active_agreements`

### 对话挂钩

- 用户说「我们写个故事吧」→ 创建/继续项目（规则）
- 系统提示注入 active agreements（相处约定）
- 项目进度写入 working attention

### 协议

`project.create` / `project.append` / `project.get` / `agreement.list` / `agreement.add`

## [S3] Out of Scope

- 多用户协作冲突、远端同步

## Tasks

- [x] T1: 0007 + project/agreement 仓储
- [x] T2: 对话规则挂钩 + prompt 注入约定
- [x] T3: WS 命令
- [x] T4: 测试（版本递增、暂停恢复、约定 supersede）
