"""平台适配器（L2，``sora.gateway`` 的子包）。

本子包只放「出站方向」的真实平台适配器：它们主动连接平台收事件、
再把回复发回去，**不经过本地 loopback HTTP 监听器**，而是进程内直接调
``LocalChannelGateway.submit()``（见 ``docs/compose/spec/qq-official-adapter-20261016.md`` §2.2）。

当前内容：

- ``qq_protocol`` —— QQ 官方机器人的纯编解码（零 IO，可完全离线测试）。

这里**不做** re-export：``qq_bot`` 等传输层模块由其他写作者维护，
在 ``__init__`` 里重导出会把「import 适配器包」和「import 网络栈」绑死，
并可能造成并行开发期的循环导入。
"""
