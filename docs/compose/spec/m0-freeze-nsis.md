---
feature: m0-freeze-nsis
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: f99142b63e454fa5a5372d5669a5e3134e8dd0e6..ce2de3e912deb809eb90d03961490dc798183062
---

# M0：PyInstaller 冻结探针 + NSIS 安装包骨架

## Report

**What was built** — `core/scripts/build_core_exe.ps1` 产出 onedir `dist/sora-core/sora-core.exe`（含 `aiosqlite` hidden-import、uvicorn hooks、可选 `sqlite_vec` collect）。`core/scripts/freeze_smoke.py` 验证冻结 exe 的 READY + `/health`。`installer/sora.nsi` 为当前用户 NSIS 探针骨架：装到 `%LOCALAPPDATA%\Sora`，卸载**不删** `data`。

**Verification**（本机）
- PyInstaller 6.22.3 onedir 构建：PASS
- `freeze_smoke.py`：`FREEZE_SMOKE_OK`（db_ok、零 Provider）
- `makensis`：**本机未安装**，`.nsi` 已交付；有 NSIS 时：
  ```
  makensis /DINSTALL_ROOT=<staging> installer\sora.nsi
  ```
- 干净机 / WebView2 / 签名：**未验收**

**Journey log**
1. uv venv 无 pip → `uv pip install --python .venv pyinstaller`。
2. SQL 驱动仍需 `--hidden-import aiosqlite`（与历史探针一致）。
3. 产物 `dist/` 不入库；只提交脚本与 `.nsi`。

## [S1] Problem

M0 要求「构建一次包含 Python 目录的 NSIS 测试安装包」，并验证 sqlite-vec 冻结收集参数。当前 Core 只能 `uv run`，壳也没有安装器配置。

## [S2] Design

### 分层（与 ADR-09 一致）

```text
NSIS 安装器（Tauri bundle 或独立脚本）
  └─ 应用目录
       ├─ sora-shell.exe（Tauri）
       ├─ core/  PyInstaller onedir（sora-core.exe + 依赖）
       └─ 资源
用户数据：%LOCALAPPDATA%\Sora\{data,objects,...}  永不装进安装目录
```

本片交付：

1. **Core onedir 构建脚本**（PyInstaller 6.x）  
   - 入口 `sora.__main__`  
   - 显式收集：`aiosqlite` hidden-import、`sqlite_vec` binaries/metadata（可选）  
   - 产物：`dist/sora-core/`（onedir）
2. **冒烟**：冻结 exe 启动并输出 `SORA_CORE_READY`，`/health` 可用
3. **NSIS 骨架**：`installer/sora.nsi` + 构建说明；Tauri `bundle.active` 可仍 false，用独立 makensis 探针验证「能装到用户目录 + 不写 Program Files 数据」
4. 文档：干净机验收清单（无 Python、中文路径）——**本机不宣称干净机通过**

### 不做

- 代码签名、自动更新、WebView2 离线包完整方案
- 多语言 NSIS UI
- 把 Live2D/模型打进安装包

### 验收（本机）

- `scripts/build_core_exe.ps1` 产出 exe，冒烟脚本通过
- 若本机有 `makensis`：生成 `Sora-Setup.exe` 探针并静默装到临时目录；否则仅交付 `.nsi` 与失败时的明确说明

## [S3] Out of Scope

- 干净虚拟机矩阵
- 签名与公证
- 增量更新平台

## Tasks

- [x] T1: PyInstaller onedir 构建脚本 — acceptance: dist/sora-core/sora-core.exe 可启动 (covers: S2)
- [x] T2: 冻结冒烟 — acceptance: READY + health 通过 (covers: S2; depends: T1)
- [x] T3: NSIS 骨架与可选 makensis 探针 — acceptance: .nsi 可构建或明确记录缺失工具 (covers: S2)
- [x] T4: 规格 Report — acceptance: 命令与结果可复现 (covers: S2; depends: T2)
