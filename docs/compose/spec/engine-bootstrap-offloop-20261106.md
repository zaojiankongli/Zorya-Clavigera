# 引导探测移出事件循环 — 2026-11-06

上一轮复审（ocr-review-triage-20261105.md）把「create_engine 的同步探测
改 to_thread」记为延后项 #4；本片收口。

## 缺口

`create_engine`（db.py）的引导路径全部跑在事件循环上：

- `verify_page_key` 每个候选做一次约 150ms 的 PBKDF2 页钥验证，多密钥
  候选时串行数百毫秒；
- `header_is_plaintext_sqlite` 读文件首页；
- `stat` 是同步系统调用。

启动期它们会把其它协程（IPC 握手、生命泵）全部卡住。

## 范围

- `core/src/sora/store/db.py`
  - 新增 `_bootstrap_plan(db_path)`：密钥解析、明文头检查、页钥验证、
    密钥仲裁（P-16 的「能打开文件的赢」）全部集中在这个**同步**函数里，
    异常（PlaintextDatabaseWithKeyError / DatabaseKeyRejectedError /
    EncryptedDatabaseWithoutKeyError / RuntimeError）原样抛出。
  - `create_engine` 改为 `await asyncio.to_thread(_bootstrap_plan, ...)`
    取计划，再按计划建引擎（加密路径挂 `async_creator_fn`，明文路径照旧）。
    `_DB_KEY_SOURCE` 的清空与赋值留在循环线程上（单一写者），语义与
    之前逐位一致；sqlcipher 探针的延迟导入保持原位（测试按模块属性
    patch 的行为不变）。
- `tests/test_engine_bootstrap_offloop.py`（新增 2 条）：
  - 活性性质：页钥验证被人为放慢到 0.3s 时，事件循环上的 10ms 计时
    协程至少走 10 步（off-loop 实测 ~30 步；若回到循环内同步执行，
    协作式调度下计数为 0）；
  - 负对照：循环内同步 sleep 时计数必然为 0——证明阈值确实能区分
    两种执行位置，门不是恒绿。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_engine_bootstrap_offloop.py`
  → 2 passed。
- 加密库相关套件：`test_database_key_rejected.py` /
  `test_db_key_on_plaintext.py` / `test_converted_database_adoption.py` /
  `test_backup_encrypted.py` / `test_converted_db_serves_coverage.py`
  → 50 passed（真实 SQLCipher 转换、错误密钥拒收、明文库带键拒绝、
  备份恢复全路径，行为与重构前逐位一致）。
- `uv run ruff check src ../tests` → All checks passed。
- 全量读数见 `output/suite-20261106.log`。

## 诚实清单（未做项）

- 0.3s 放慢与 10ms tick 都是测试常量；阈值 10 步落在两个方向都有倍数级
  余量的位置（阻塞时为 0、off-loop 时约 30），不是性能固定值。
- to_thread 的线程池执行器是 asyncio 默认的；引导探测每进程只发生
  一两次，不值得为它引入专用执行器。
