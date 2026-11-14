# Envelope.type 枚举化 — 2026-11-09

延后项（两轮 triage 留档）收口：拼错的信封类型在**边界**就被拒绝，
不再是穿过边界后才在 dispatch 表里查空。

## 缺口

`Envelope.type: str` 完全不设防：线上任意拼错的类型（如
`"health.getttt"`）通过 parse_envelope 进入 dispatch 才落进
unknown_command——注释里「nothing could tell it apart from a typo」的初衷
在信封层是空的。

## 范围

- `core/src/sora/protocol/messages.py`
  - `Envelope.type: CommandType | EventType`（两个 StrEnum 的并集）。
    pydantic 按值校验：合法的字符串字面量照常收（线上仍是纯字符串），
    拼错的在 `parse_envelope`/`model_validate` 处抛 ValidationError，
    ipc/server 的既有捕获把它映射成 `bad_request`。
  - `make_conversation_event` 的 `type_` 注解同步收紧。
- `core/scripts/generate_protocol.py`：Envelope 接口的 `type` 字段引用
  下方导出的 `CommandType | EventType` 别名（264 个成员，即 CommandType 182 +
  EventType 82；内联展开会把
  接口行撑到不可读）；重生成 `packages/protocol/src/envelope.ts` 与
  `schemas/envelope.schema.json`、fixtures（round-trip 校验在生成器内
  通过）。
- `tests/test_core.py`：test_unknown_command 改写——拼错类型断言
  ValidationError（边界拒绝）；unknown_command 兜底分支用合法
  EventType（health.state 不在命令表）经 handle_command 验证仍成立。
- 全测试面的 `Envelope(type="...")` 字面量扫描：探针当时放在 `output/qoder_chat/`，
  而 `output/` 被 gitignore，脚本与读数都不在仓库里，无法从仓库复核。它能说明的只是
  「写这一片时扫过一遍」；后续要复核只能在仓库内重写这个扫描。

## Verification（真实跑过的命令与读数）

- 协议相关套件：test_core / test_protocol_surface / test_ipc_dispatch /
  test_qq_protocol / test_active_run_protocol → 155 passed。
- `shell_build.py` → SHELL_BUILD_OK（TS 接口字段收紧后 shell 侧零改动
  编译通过：壳发送的是裸 JSON，不 import Envelope 接口）。
- `generate_protocol.py` 重生成：envelope.ts 的 type 字段变为
  `CommandType | EventType`，fixtures round-trip 通过。
- 全量读数当时写在 `output/suite-20261109.log`（`output/` 被 gitignore，仓库里没有
  这份日志）。

## 连带修复：解析失败回显 reply_to（全量第一轮暴露）

WS onboarding 流用例固定的行为：发送 `"not.a.command"`（id 合法）应收到
带 `reply_to` 回显的 error——类型校验收紧后该载荷在 parse 处失败，错误
信封不再经过 reply_to 赋值路径，`reply_to` 变成 None，客户端无法把错误
对上自己的请求。

修复：

- `ipc/server.py` 新增 `_salvage_id(raw)`：从解析失败的载荷 best-effort
  救回请求 id（载荷是 dict 且 id 是合法 UUID 才返回）；两个
  ValidationError 捕获点（首条 auth 与消息循环）都把它传给 make_error。
- `make_error` 增可选 `reply_to` 参数（Envelope 模型允许赋值，函数原来
  只是没暴露）。
- 覆盖的测试就是既有用例本身（test_onboarding.py 的 WS 流），无需新文件。

语义：bad_request + reply_to 回显 = 错误可关联；解析层拒绝（而非
dispatch 层拒绝）对客户端可观察的差异只有错误消息文本。

## 诚实清单（未做项）

- 旧版壳（若存在）发送本 build 未收录的类型时，错误从 unknown_command
  变为 bad_request——协议语义等价（都是拒绝），PROTOCOL_REVISION 未动
  （类型集合与两枚举同源生成，不会出现壳有而 Core 无的类型）。
- make_conversation_event 未改名（延后清单另行留档，价值低）。
