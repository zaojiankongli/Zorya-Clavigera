# Tauri shell placeholder

M0 第一片只建立目录边界。窗口、托盘、子进程监督与 WebView2 处理在后续切片实现。

约定：

- 壳选定数据目录并传给 Python Core 绝对路径
- 通过启动握手读取 `SORA_CORE_READY` 行获取 host/port/token
- 关窗进托盘；显式退出才结束 Core
