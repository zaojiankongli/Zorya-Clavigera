# B4 收口第一片 · 人格包成为可用的人格（persona pack consumer）

> 上一片：`b4-content-pack-manifest-20261031.md` 的诚实清单第一条——
「三类包都还不能被使用：`kind` 只是分类，消费者都还没写」

## 1. 本片范围（以及刻意不做的决定）

**做**：`kind="persona"` 的包 → 运行时 `PersonaProfile` 的纯函数转换，
以及 scan → profiles 的组合缝。数据文件、无动态导入——ADR 画的那条线在这里再画一遍。

**不做（且是决定不是疏忽）**：把包人格**注册进 DEFAULT registry**。哪个人格生效
是产品选择（按包选择、按设置选择、还是最近安装者胜出），没有这个决定就注册，
等于让最新的包悄悄接管人格。`persona_registry_from_scan` 返回 **profiles 元组**，
选择留给有 IPC 与设置面的下一片。

## 2. 实现范围（`content_pack.py` 追加）

| 件 | 语义 |
|---|---|
| `persona_profile_from_pack(pack)` | `kind` 必须是 persona；`blocks.json`（manifest 的 `entry`）列出 (order, section, file)；每个 file **必须是 manifest 已声明的资源**；转成 `PersonaProfile(id=pack_id, version=api_version, blocks=...)` |
| `persona_registry_from_scan(scan)` | 逐个转换已挂载的 persona 包；坏的跳过——一个坏包不能把整条注册缝拖垮（fail-soft 与 diag 的拒收报告同一哲学） |

**安全要点**：`blocks.json` 引用未声明资源 → 拒绝。manifest 是唯一的资源审计面，
绕开它就等于给 prompt 开了第二条未经哈希校验的注入路径。

## 3. 验证

| 项 | 读数 |
|---|---|
| `tests/test_persona_pack.py`（新） | **6 passed** |
| 负对照 | 实现前 ImportError 红（函数不存在） |
| `test_architecture_layers` / `test_content_pack` | 43 passed（capability→persona 是向低层 import，分层门放行） |
| `ruff` | `All checks passed!` |
| 全量 `uv run pytest -q` | 首跑 **1 failed, 4162 passed**（4156 → 4162，+6 即本片；唯一红又是 `test_temp_root` 抓到我的调试脚本，删目录后 24 passed） |

### 3.1 六条测试固定什么

1. 包 → profile（blocks 按 order 排序，id=pack_id）；2. 转出的 profile 能注册进
   `PersonaProfileRegistry` 并像内置人格一样 select；
3. `blocks.json` 引用未声明资源 → 拒绝（prompt 的第二条注入路径被堵）；
4. 畸形 blocks 文件 → 拒绝；5. 非 persona 包 → 类型错误；
6. **scan 缝**：混合好坏包时只返回能转的（一个坏包不拖垮注册缝）。

### 3.2 踩的坑（如实记）

- 测试 helper 构造了 `PackManifest` **内存对象**却从没把 manifest.json 写到盘上，
  前三个测试（直接调转换函数）全绿——直到 scan 缝的测试暴露 `manifest_missing`。
  又一次「单测自洽、缝上见亡」：**凡是过盘的验证，测试 fixture 就必须真的写入**。
- `persona_profile_from_pack` 的返回注解引用了函数内延迟导入的类型 → F821；
  capability→persona 是向低层 import（分层门放行），import 应该在模块顶。

## 4. 诚实清单（未做）

- **没有「哪个人格生效」的选择**：composition 尚未消费 `persona_registry_from_scan`
  （RunController 的 `persona_profile_id` 生产路径仍是 None=内置默认）。需要 IPC + 设置面，
  是下一个切片；在它完成前，人格包是**可验证、可转换、待选择**。
- **theme/voice 两类包的消费者仍未写**：本片只关了 persona 一类。
- **`api_version` 直接成为 profile version**：语义上包版本与人格版本是两回事，
  现在借用；若将来包内人格迭代，需要独立 version 字段。
- **diag 不显示已转换的 profiles**：拒收列表已可见，转换结果尚未入 diag——
  下一片接 composition 时一并接。