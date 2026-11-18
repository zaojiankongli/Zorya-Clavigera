"""平台适配器（L2，``sora.gateway`` 的子包）。

本子包只放「出站方向」的真实平台适配器：它们主动连接平台收事件、
再把回复发回去，**不经过本地 loopback HTTP 监听器**，而是进程内直接调
``LocalChannelGateway.submit()``。

当前内容：

- ``onebot_bot`` —— SnowLuma / OneBot v11 反向 WebSocket 通道（QQ 由 SnowLuma 承担）。
- ``twitch_chat`` —— 只读弹幕，往观众池放消息，不开回合。
- ``desktop_executor`` / ``link_peer`` —— 桌面动作与联动通道。

这里**不做** re-export：传输层模块由其他写作者维护，在 ``__init__`` 里
重导出会把「import 适配器包」和「import 网络栈」绑死，并可能造成并行
开发期的循环导入。
"""
