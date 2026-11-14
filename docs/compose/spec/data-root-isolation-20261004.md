# 数据根隔离：`--data-dir` 与 `SORA_DATA_ROOT` 不等价（2026-10-04）

- 状态：本地验证（见 S3）；由 D4 原生前提检查撞出，不是计划内切片
- 服务目标：E2（数据恢复与隐私边界）、F2 前置；AGENTS 硬约束「用户数据在 `%LOCALAPPDATA%\Sora`」
- 相关：`docs/compose/spec/native-desktop-acceptance.md` §1.3（已按本片的读数纠正）

## [S1] 怎么撞出来的

重冻 Core 之后用 `sora-core.exe --data-dir <临时目录>` 起一次做原生前提检查，`/health` 报
`chat=configured, embedding=configured`，而数据库确实落在临时目录。同一个二进制换成
`SORA_DATA_ROOT=<临时目录>` 时读数又不同。两条通道各自认一个入口，说明「隔离启动」这件事
从来没有真正成立过。

读代码确认（`core/src/sora/config.py`）：

- `provider_env_file()` 只认环境变量 `SORA_DATA_ROOT`；
- `resolve_paths()` 只认 `--data-dir` 旗标，**回退分支直接走 `default_paths()`**，
  从不读那个变量。

于是两种"隔离"各错一半：

| 入口 | 数据库/对象仓 | Provider 配置（含 DPAPI 密钥文件） |
| --- | --- | --- |
| `--data-dir X`（旗标） | 搬到 X | **仍在机器级 `%LOCALAPPDATA%\Sora`** |
| `SORA_DATA_ROOT=X`（变量） | **仍在机器级** | 搬到 X |

第二种更糟：一次号称离线的烟测（本仓上一轮 `acceptance_smoke.py` 就是这么跑的）
把 SQLite 写进了真实用户数据根，而读数看起来像隔离成功。**"零 Provider"的结论当时并不成立**，
本片把它纠正过来并记录在案。

## [S2] 修法

两处都改，目标是「旗标与变量等价，且两者都同时搬走数据与配置」：

1. `config.resolve_paths()` 回退分支先读 `SORA_DATA_ROOT`，把它当**数据根**
   （`_paths_for_root`，data/cache/logs 为其兄弟目录），没有才回落 `default_paths()`。
   这与 `provider_env_file()` 已有的优先级（变量 > 每用户 app-data 目录）对齐。
2. `app.open_store()` 在显式给了 `data_dir` 时把它发布成 `SORA_DATA_ROOT`。
   配置读取点散在 `ports/*`、`model_profiles`、`voice`、`embedding` 里，拿不到这些
   已解析的 paths；在边界上把入口统一成一个环境变量，比把 root 一路穿到六个调用点更稳。
   **只在显式给旗标时**才动环境，默认启动与嵌入式调用不擅自改别人的进程环境。

不做的：不把 `--data-dir` 与变量冲突时定义为"旗标覆盖变量"以外的语义——现在
`resolve_paths(None)` 会读变量，`open_store(data_dir=X)` 会把变量改写成 X 的根，
后写者胜；这条语义在用例里固定，不在注释里含糊过去。

## [S3] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `tests/test_data_root_isolation.py`（新增 3 例：旗标搬走配置通道 / 沙箱无配置文件时 fail-closed 不回落到机器级 / 默认启动不改环境） | **与 `test_main_cli.py` 合跑 9 passed** |
| 冻结包实读（修复前） | `--data-dir <空目录>` 起：`chat=configured, embedding=configured`（配置仍读机器级那份）；`SORA_MODEL_PROFILE=offline-v1` 加上同一旗标：`embedding` 仍 configured |
| 冻结包实读（修复后，重冻于 22:02 UTC） | 两条入口都 `六类全 disabled`、`model_profile=offline-v1`；数据库分别落在 `<旗标>/state.db` 与 `<变量>/data/state.db` —— 旗标与变量从此等价，各按自己的目录约定 |
| 全量 `uv run pytest -q`（终态树：含 frozen_smoke 期望值改动之后；跑期间不碰源码） | **1702 passed, 9 skipped, 3 xfailed** in 685.87s，PYTEST_EXIT=0 |
| ruff（锁版 0.16.8） | All checks passed |
| `scripts/frozen_smoke.py` | `FROZEN_SMOKE_OK`（含 "no token in runtime logs"，ADR-06）；经聚合门 `perf_all.py --only frozen-smoke` 同样 `PERF_ALL_OK`（2.9s） |
| 变异反打 A：`resolve_paths` 不再读变量 → 恰好变量那条用例红 | 已复原 |
| 变异反打 B：`open_store` 不再发布变量 → 恰好两条旗标用例红 | 已复原 |
| 聚合门 `uv run python scripts/perf_all.py`（全 18 步，非 --quick） | **18/18 ok，0 FAIL**，`PERF_ALL_OK`，269.9s——含 `protocol_drift.py`（新命令枚举与已提交 TS 一致）、`shell_build.py`、`e2e_memory.py`、`frozen_smoke.py`（本批改过它的期望值）、`explain_hotpaths.py`（本批新增归档那条）、`stmt_attribution.py`、`db_growth.py` |
| 工具链修复 | venv 里没有 `Scripts/ruff.exe` 才是 `uv run ruff` 落到 PATH 旧版的根因；`uv pip install --reinstall ruff==0.16.8` 补回 shim 后 `uv run ruff --version = 0.12.4→0.16.8`，`uv run ruff check src ../tests scripts ../scripts` = All checks passed。另记：`uv sync --extra dev --extra vector` 会剪掉不在锁里的按需安装（pyinstaller / sqlcipher3 / setuptools / pywin32-ctypes），本批已按原版本装回并写进 AGENTS 的环境注意 |

### 顺带纠正的一道门禁：`frozen_smoke.py` 把缺陷当成了期望值

它启动冻结包时传 `--data-dir <临时目录>`，然后拿**父进程**的
`resolve_provider_status()` 当期望值比对。修复前两边都读机器级配置所以恒等——
那道门其实什么都没验；修复后子进程真的隔离了，门立刻以
`expected={chat:configured,...} actual={全 disabled}` 的形式失败。
现在期望值在**子进程同一个数据根下**计算（临时把父进程的 `SORA_DATA_ROOT` 指过去再复原），
门变成"隔离根里的冻结包应当报出该根应有的 Provider 状态"，
顺带证明了旗标与变量等价。这类"门自己没前提"的形态与本仓 `KNOWN_UNCOVERED`、
自证夹具那几条是同一族。

## [S4] 遗留

1. 这台机器上「零 Provider 前提」现在可以真正确立（空的配置根 + 任一入口），
   但**用户实际配置过的那份仍在机器级数据根**——所以任何号称隔离的读数都必须写清用的是
   哪个入口，否则一片空白也可能是"读错了根"。
2. 「离线档位是否应当约束 embedding」本轮无法判定：修复前 `embedding=configured` 是
   通道错配造成的，不是档位语义。留作单独问题，别在这一片顺手下结论。
3. 上一轮所有以 `SORA_DATA_ROOT` 做的"隔离"读数都要按本片重新解释——数据库当时
   落在真实用户数据根。原生清单 §1.3 已就地纠正，不改写历史数字。
4. 两个入口的目录布局不同（旗标是数据叶、变量是数据根），这是既有 `resolve_paths`
   约定，本片没改；如果要统一，需要单独一片并同步壳侧 `core_process.rs` 的约定。
