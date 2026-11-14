# 富媒体出站：助手回复的媒体资产回到 OneBot — 2026-11-08

backlog 里「富媒体出站」标注的是 Core 侧只发文本、媒体资产留在
对象仓里没有回程。本篇把这条回程接通：网关响应带出助手消息的
媒体资产引用，OneBot 适配器读回字节、按媒体类型构造消息段，
回复动作的 message 变成「文本段 + 媒体段」的数组。

## 一手依据

OneBot v11 的 message 字段允许字符串或消息段数组。SnowLuma 的
message schema 接受 text / image / record / file 四类段，
媒体字节以 base64:// 前缀放在 data.file 里。段顺序就是显示顺序。

## 改动

- onebot_protocol.py：新增 media_segment 与 message_array。
  媒体类型到段类型的映射是 image/* → image、audio/* → record、
  其余 → file；字节统一编码成 base64:// 放在 data.file。
  private_action / group_action 的 message 参数接受字符串或数组，
  reply_action 增可选 segments，有段时拼成数组。
- gateway/store.py：outcome 查询增 m.media_assets AS reply_media_assets。
- gateway/service.py：_response 在回复存在时把 reply_media_assets
  放进响应；JSON 文本解析成列表后才出边界。
- onebot_bot.py：_answer 返回 (reply_text, media_assets)，
  新增 _outbound_segments 按引用读回对象仓字节并构造段。
  读不到字节的引用跳过并计 dropped_attachments，文本照常发。

## Verification（真实跑过的命令与读数）

- test_onebot_channel.py → 71 passed（新增五条：媒体段与
  带媒体段的回复构造、无段时保持纯文本、真对象仓的语音资产经
  出口路径发成 record 段、读不到媒体字节时降级成纯文本并计数、
  真 WS 连接上的整段出站）。既有 66 条保持绿。
- test_onebot_channel.py + test_gateway.py → 131 passed。
- ruff 全范围 → All checks passed。
- 全档 uv run python scripts/verify_tree.py → VERIFY_TREE_OK 25
  gate(s)、退出码 0（1486.7s，output/verify-tree-full-20261108-outbound.log）；
  11 道门 + 14 条旅程全绿，内含全量 pytest。
- 三条历史顺序敏感用例单独跑或合跑均通过（4.07s / 2.38s / 7.08s）。

## 诚实清单（未做项）

- 图片出站的真实 QQ 端到端仍需运行中的 SnowLuma 实例并登录。
- 视频/文件段的入站只有存储路，没有识别路。
- TTS 路线仍等你的决定；当前没有 TTS Provider 时出站只有文本。
