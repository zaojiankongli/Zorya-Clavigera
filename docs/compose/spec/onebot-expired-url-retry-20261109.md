# 失效图片直链经 get_image 动作重试获取 — 2026-11-09

OneBot 的图片段带有网络下载地址与本地缓存标识。网络地址有有效期限，过期后返回 403、404 或者网络异常。本片给失效直链补上重试：拿缓存标识重新取一次下载地址，再抓一次字节。

## 机制

- 解析层记录关联：`onebot_protocol.py` 解析图片段时，若数据内同时给出合法网络地址与文件标识，在 `OneBotInbound.image_fallbacks` 保存两者关联。文件标识本身也是网络地址时跳过。
- 下载失败触发重试：`onebot_bot.py` 收集媒体时抓取网络地址。抓取抛出网络错误，且该地址有未重试过的文件标识，适配器暂停计入丢弃，向 WebSocket 发 `get_image` 动作取最新的下载地址。
- 回包派发与恢复：动作回包解析出新地址后重新调度派发。新地址下载成功即写入对象仓，`image_retries_resolved` 加一，丢弃计数保持为零，图片进入消息上下文。
- 失败安全终止：`get_image` 动作超时、返回错误状态码，或者新地址再次抓取失败时，该标识已在已重试集合中。适配器增加 `dropped_attachments` 计数，文本消息照常发送，对话不中断。

## Verification（真实跑过的命令与读数）

- `tests/test_onebot_channel.py` → **77 passed**（新增 4 条：关联提取、重试恢复写入对象仓、动作失败安全丢弃、二次失效不循环重试；既有 73 条保持绿）。
- `uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- 受影响网关套件（`test_qq_inbound_media` / `test_gateway` / `test_inbound_message_chain` / `test_check_onebot_bridge`）→ **115 passed**。
- `scripts/verify_onebot_channel.py` → `ONEBOT_CHANNEL_E2E_OK`（真 Core 进程四段旅程）。
- `scripts/verify_tree.py --structure` → `VERIFY_TREE_STRUCTURE_OK 9 gate(s)`。

## 诚实清单（未做项）

- 真实账号端到端验证需要本机运行已经登录的 SnowLuma 实例。
- 视频与文件段当前只有存储路径，未接通识别路径。
