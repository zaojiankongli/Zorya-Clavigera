---
feature: stack-verification
status: partial-compatibility-verified
updated: 2026-09-16
---

# 技术选型局部验证记录

对应 [架构与技术选型 v2](companion-architecture-v2.md)。
这是一组实际执行过的兼容性探针，不是完整应用、真实模型质量或全部平台的验收。

## 1. 环境与隔离

- Windows 11 x64。
- CPython 3.12.10，SQLite 3.49.1。
- 使用 uv 临时依赖环境，不修改全局 Python 包。
- 使用 `TestModel`，设置 `models.ALLOW_MODEL_REQUESTS = False`。
- 未调用付费模型，未下载语音或 embedding 权重，未连接 Milvus。
- 未配置日志/遥测 exporter；未进行进程网络抓包，因此不宣称完成全依赖零出网审计。

原始探针脚本和临时依赖锁已在计划统一后清理；本文件保留已完成的检查范围、观察结果和后续补测要求。

## 2. 运行时探针

执行结果：通过，6 项检查。

| 检查 | 实际覆盖 | 不覆盖 |
|---|---|---|
| 类型化模型输出 | TestModel -> Pydantic Decision | 真实网关的 structured output 兼容性 |
| 延迟工具与批准恢复 | 未批准不执行；消息序列化后新 Agent 恢复，执行一次 | SQLite 操作日志、进程崩溃和重复用户确认的全流程 |
| 文本流 | 流式片段合并为期望文本 | 网络中断、实际供应商的 token/工具事件 |
| ORM + SQLite | asyncio、事务、WAL、FTS5 写入和检索 | Alembic 迁移、大数据量、并发压力 |
| 调度 | AsyncIOScheduler 启停、coalesce 配置 | 休眠、时区变化与业务触发去重 |
| WebSocket | FastAPI TestClient 进程内往返 | Uvicorn 实际监听、认证与重连协议 |

观察到的版本：

```text
pydantic-ai-slim 2.43.0
pydantic        2.13.5
openai          3.14.1
fastapi         0.141.1
uvicorn         0.53.0
SQLAlchemy      2.0.54
alembic         1.20.0
aiosqlite       0.22.1
APScheduler     3.11.3
httpx           0.28.1
pydantic-settings 2.15.0
keyring         25.7.0
platformdirs    4.11.8
tzdata          2026.4
```

第一轮探针使用旧 `Agent(..., instrument=False)` 写法，实际版本拒绝该参数。
检查安装包的函数签名后移除，最终运行通过。由此决定包版本与示例必须共同验证，
不能把旧文档片段当成当前 API。

## 3. sqlite-vec 源码探针

使用 `sqlite-vec 0.1.9`，实际扩展返回 `v0.1.9`。
四项检查均通过：

1. SQLAlchemy asyncio 的 `connect` 事件通过 `run_async()` 加载扩展。
2. float32 向量的 cosine KNN 返回正确 ID 与距离。
3. 销毁连接池后重新连接，再次加载扩展，总计加载两条连接。
4. 删除一个向量后，查询不再返回该 ID。

测试使用手工三维向量，不证明中文语义质量、过滤能力或大规模性能。
删除测试仅覆盖该 SQLite 扩展，不证明远端 Milvus 的删除收敛。

## 4. 冻结 EXE 探针

构建工具：PyInstaller 6.22.3，onedir，产物位于本机临时目录：
`%TEMP%\sora-stack-review-20260916\dist\sora-vector-probe\`。
不把生成的 EXE、DLL 和构建中间文件放进项目。

第一轮 EXE 启动失败：

```text
ModuleNotFoundError: No module named 'aiosqlite'
```

原因：SQLAlchemy 按方言动态加载驱动，静态扫描没有自动收集到。
修正构建参数后重新构建并运行 EXE，四项向量探针通过，退出码 0。

必要收集配置：

```text
--collect-binaries sqlite_vec
--hidden-import aiosqlite
--copy-metadata sqlite-vec
```

`copy-metadata` 用于探针/应用通过 `importlib.metadata` 查询版本的场景。
构建中的 MySQL/PostgreSQL 可选驱动缺失警告不影响本次 SQLite 目标，
但不能据此声称那些数据库也已支持。

这次结果证明本机能构建并运行包含 sqlite-vec 的最小冻结程序。
尚未证明：完整 Core 的 provider 动态加载、Tauri 资源目录布局、NSIS 安装、
无 Python 的干净机器、WebView2、Live2D、系统凭据与语音。

## 5. 后续复测

正式 M0 应把收集规则转成项目自己的 `.spec`/hook，并重新生成可审计的依赖锁；
不能把本记录中的临时探针材料当作应用测试套件。

## 6. 选型结论

保留 Pydantic AI slim 作为模型运行层候选，SQLite/aiosqlite 为事实库基线，
sqlite-vec 为可选本地向量实现，PyInstaller onedir 为包装路线。
这些组合已有局部实测支持。MiMo TTS 已完成官方文档核查和离线协议探针：
当前 OpenAI SDK 能发送 `assistant` 精确台词、`冰糖`/`pcm16` 参数并解析模拟 SSE 音频增量。
该探针没有真实网络请求，尚未验证 MiMo Key、实际首音延迟、音质、配额和取消时的服务端行为。
Omni 仅完成可选架构设计。其余平台、供应商、完整生命周期与体验指标继续按 M0-M5 验收。
