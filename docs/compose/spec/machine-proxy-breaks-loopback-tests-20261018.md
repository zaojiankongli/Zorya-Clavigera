---
feature: machine-proxy-breaks-loopback-tests
status: environment diagnosis (no code change); root cause proven; workaround verified
updated: 2026-10-18
baseline: 未提交工作树
---

# 46 个 QQ 测试一起变红——是这台机器的代理，不是代码

## 1. 现象与第一反应

跑全套件：`test_qq_adapter.py` **46 failed / 29 passed**，全是 asyncio 超时。
再跑一次：**同样 46 个**——**可复现，不是偶发**。
文件**未改动**（`test_qq_adapter.py`、`qq_fake_server.py`、`qq_bot.py` 都是 10-17 的时间戳）。
**第一反应是环境问题——但没有归咎了事，逐层量到了根因。**

## 2. 十步排查（每步一个可证伪的读数）

```text
① test_qq_adapter 单独跑       -> 46 failed（可复现）
② loopback bind/connect/HTTP  -> 全部 OK           <- 网络栈没坏
③ QqFakeServer 直接启动        -> 正常、空闲 0.3s 不挂  <- fake 没坏
④ 复现适配器连接               -> error=core_unavailable
   -> 我的复现上下文缺 runs/conversations（假问题，修掉再测）
⑤ 完整上下文再复现             -> error=token_rejected，但 fake 的
   token_requests=0            <- 关键：fake 根本没收到请求
⑥ 读适配器源码                 -> 非 200 一律映射 token_rejected
   （诚实的映射，但掩盖了"请求根本没到达"这一层）
⑦ 直接用 httpx POST 那个 URL   -> status=502、空 body、fake 计数 0
⑧ httpx 环境代理解析           -> {'http': 'http://127.0.0.1:7897', ...}
⑨ trust_env=False 重发         -> status=200，fake 计数 1        <- 实锤
⑩ urllib.getproxies()          -> 读到了 Windows 注册表系统代理
```

## 3. 根因

会话间隔里，本机的代理客户端**打开了 Windows 系统代理**：

```text
注册表 ProxyEnable=1  ProxyServer=127.0.0.1:7897
监听者: com.vortex.helper (PID 15996, C:\Users\饶策\.config\com.vortex.helper\...)
```

**Python 的 `urllib.getproxies()` 在 Windows 上会读注册表**（`getproxies_registry`），
于是 `httpx`（默认 `trust_env=True`）把**所有**请求——**包括发往 127.0.0.1 的**——
都交给这个代理；代理对本地 fake 服务返回 **502 空 body**。
**全部 46 个测试因此超时/失败，一行代码都没改。**

## 4. 验证修复

```text
NO_PROXY=127.0.0.1,localhost
  -> 直接 httpx POST: status=200, fake token_requests=1
  -> 整个 test_qq_adapter.py: 75 passed / 0 failed（1:36）
```

## 5. 定性与边界

- **后续观察（同日稍晚）**：代理客户端**退出了**（注册表 `ProxyEnable` 变回 0），
  环境自愈。**QQ 套件不加 `NO_PROXY` 直接跑：75 passed（53.97s）**——
  **这反过来确认了诊断**：变量消失、故障消失，二者绑定。
  全套件 **2983 passed / 0 failed**，无需任何 workaround。
  操作提示保留：若代理再次开启，恢复 `$env:NO_PROXY='127.0.0.1,localhost'` 即可。
- **这不是产品缺陷**：产品向**外网**（`api.bot.qq.com`）发请求时走系统代理是**正确**行为；
  坏的是**那台代理拦截了 loopback**——它没有把 `127.0.0.1` 排除在外。
- **本轮没有改 `qq_bot.py`**（并发写者的地盘）。**留给后续产品决策**：
  适配器的 httpx client 是否应显式 `trust_env=False`（它只与配置给的 base URL 通信，
  环境代理对它没有意义），或至少对 loopback 加兜底——
  **这是产品行为变更，不该由一次环境故障顺手带出来**。
- **失败模式值得记住**：`token_rejected` 这个错误码**诚实地反映了 HTTP 层**
  （非 200 即此），但在代理拦截的场景下**把"请求根本没发出去"伪装成了"凭证被拒"**——
  联调时会找错方向。若将来要改，方向是**区分"HTTP 层拒绝"与"根本没到达"**，
  但**不能把代理错误文本带进日志/状态**（该适配器的既有纪律）。
- **操作提示**：在这台机器上跑 QQ/网关相关测试前
  `$env:NO_PROXY='127.0.0.1,localhost'`，或先关闭系统代理。
- 排查中我自己的探针也错了两次：复现上下文**缺 runs/conversations** 导致
  `core_unavailable`（假问题）；随后**用错 token** 观察到 `token_rejected`
  （适配器真实 HTTP 调用按设计工作）——**两次都是先证伪自己的探针，再谈结论**。
