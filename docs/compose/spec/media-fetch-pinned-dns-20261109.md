# 附件下载门固定地址 + provider 端口直连 — 2026-11-09

qq-inbound-media-20261103.md 的诚实清单留着一条：下载门先解析、再连接，
两次之间 DNS 可能被换掉（DNS 重绑定），恶意主机名能把已通过「全局可路由
」校验的连接引到内网地址。本片把连接固定在校验过的地址上，窗口关闭。

本片还修了同一批测试暴露的第二件事：QQ 适配器与各 provider 端口的
httpx 客户端没有 trust_env=False，系统代理（Windows 设置里的
127.0.0.1:7897）把发往本机假平台与假 ASR 服务的请求截走——51 条
test_qq_adapter 用例超时、三条 OneBot ASR 用例拿到 502 空体，httpx
请求根本没到达本机 server（原始 socket 与 anyio 直连同端口均 200，
只有 httpx 走代理）。P-388 给 media_fetch 建立的「网关地址由用户
显式配置、环境代理不该截走它」纪律，本片补齐到其余端口。

## 改动

- core/src/sora/gateway/adapters/media_fetch.py
  - _resolve_pinned(host, port)：主机名解析成 (family, sockaddr) 列表，
    替代原来只回布尔值的 _is_global_address。
  - _addresses_are_global(infos)：对已解析的地址列表做同一套判定
    （回环、私有、链路本地、保留、组播、未指定、IPv4-mapped IPv6、
    RFC 6598 共享地址空间），规则与旧路径逐条一致。
  - 新增 _PinnedAddressBackend（继承 httpcore.AsyncNetworkBackend）：
    connect_tcp 忽略 URL 主机名，把连接直接拨到校验过的地址表上；
    全部地址失败时抛 ConnectError。连接后逐项应用 httpcore 传入的
    socket_options（TCP_NODELAY 等，与 AnyIOBackend 的系统路径一致）。
    TLS 的 SNI 与证书校验仍按 URL 主机名走——那一步在 start_tls 里，
    与拨号地址互不影响。
  - fetch()：生产路径把 _PinnedAddressBackend 注入
    httpx.AsyncHTTPTransport 背后的 httpcore.AsyncConnectionPool
    （transport._pool），连接阶段不再查询系统 DNS。测试路径
    （allow_private_hosts 或调用方自带 transport）保持原行为。
  - 既有语义不变：scheme 门、URL 形状门、体量上限、读取期限、
    状态码门、空体拒绝、错误码闭词汇全部保持原样。
- provider 端口补 trust_env=False（同一纪律，P-388 先例的收尾）：
  gateway/adapters/qq_bot.py（token 与网关地址请求）、ports/voice.py
  （recognizer 的 ASR 上传与 TTS）、ports/model.py（chat 流式）、
  ports/vision.py、ports/omni.py、ports/embedding.py、ports/decision.py。
  网关地址全部由用户显式配置（或测试里的本机假服务），凭据不该经过
  系统代理；本机假服务被代理 502 的实证见上面的第二件事。
- output/qoder_chat/probe_pinned_backend.py：行为探针。本机 127.0.0.1
  起一个真 HTTP 服务，URL 主机名用系统 DNS 解析不出来的假域名，地址表
  只含回环 sockaddr。固定后端忽略主机名直接拨表里的地址，请求成功，
  证明连接确实由地址表决定（DNS 查不到的域名也能到已校验的地址）。
- output/qoder_chat/probe_httpx_get.py / probe_asr_direct.py /
  probe_raw_socket.py / probe_anyio_direct.py：代理截走的取证链——
  httpx GET 本机 server 得 502 空体且 server 零命中；原始 socket 与
  anyio connect_tcp 同端口均 200；httpx._utils.get_environment_proxies()
  打出 {'http://': 'http://127.0.0.1:7897', 'https://':
  'http://127.0.0.1:7897'}（Windows 系统代理）。

## Verification（真实跑过的命令与读数）

- 行为探针 uv run python ../output/qoder_chat/probe_pinned_backend.py
  → pinned_status: 200 body: pinned-probe-ok；PINNED_BACKEND_OK。
  DNS 解析不出主机名的 URL 拿到了本机服务的响应：连接由地址表决定，
  重绑定窗口不存在。
- uv run pytest -q -c pyproject.toml ../tests/test_qq_inbound_media.py
  ../tests/test_vision_attachment.py → 51 passed（门的九种拒绝、
  四种体量/状态/空体、事件解析、接线全部保持绿）。
- trust_env=False 补齐后的回归：test_qq_adapter / test_voice_ports /
  test_chained_voice / test_onebot_channel 合跑 → **167 passed**
  （output/ports-trust-env.log；此前 51 failed 的超时与 502 全部恢复）。
- 全量 `cd core && uv run pytest -q` → **4548 passed / 10 skipped /
  0 failed**（1426.08s，`output/suite-20261110-pinned.log`）。
- `perf_all.py --quick` → **PERF_ALL_OK**（20 步 338.3s，仅 1 个既有
  known failure privacy-restore-drill；`output/perf-quick-20261110.log`）。
- 浏览器旅程：e2e_ui 32 步、e2e_appearance 23 步、e2e_memory 18 步，
  全部 PASS（`output/e2e-ui-20261110.log` 等三份）。
- 冻结产物按纪律重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK（frozen exe is at least as new
  as core/src/sora）。
- uv run ruff check src ../tests scripts ../scripts → All checks passed。

## 诚实清单（未做项）

- 探针用明文 http 指向假域名验证拨号行为；生产门对非 loopback http
  与私有地址的拒绝保持原样，真实 https 端到端仍需真实平台联调。
- 测试路径（allow_private_hosts、自带 transport）不做固定：它们由
  测试自己控制地址，固定语义属于生产门。
