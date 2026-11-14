# 开发工具链的定位：node 与 pnpm 常常装在 PATH 之外。
#
# 门禁脚本与 node 行为门都用它。只认 PATH 会让「装了但没配 PATH」的机器静默跳过
# 整道门，报告里只留一个 SKIPPED，看起来一切正常——这是已经发生过的事：
#   1. 八份测试用 shutil.which("node")，本机 node 只在 nvm 的版本目录里，
#      字幕判定、情绪手势、推流层打开、系统浏览器分支长期处于 skipped；
#   2. shell_lint.py / shell_build.py 用 shutil.which("pnpm")，本机 pnpm 只在
#      corepack 目录里，壳的 ESLint 与构建两道门长期处于 skipped。
# 查找顺序：显式环境变量 > PATH > 各自安装器留下的目录。

from __future__ import annotations

import os
import shutil
from pathlib import Path


def _existing(paths: list[Path]) -> Path | None:
    for path in paths:
        if path.is_file():
            return path
    return None


def _nvm_versions(nvm_home: Path) -> list[Path]:
    if not nvm_home.is_dir():
        return []
    found = [entry / "node.exe" for entry in nvm_home.iterdir() if entry.is_dir()]
    return sorted((path for path in found if path.is_file()), reverse=True)


def find_node() -> str | None:
    """node 可执行文件的路径；找不到时返回 None。"""

    override = os.environ.get("SORA_NODE", "").strip()
    if override:
        return override
    on_path = shutil.which("node")
    if on_path:
        return on_path
    candidates: list[Path] = []
    symlink = os.environ.get("NVM_SYMLINK", "").strip()
    if symlink:
        candidates.append(Path(symlink) / "node.exe")
    nvm_home = os.environ.get("NVM_HOME", "").strip()
    if nvm_home:
        candidates.extend(_nvm_versions(Path(nvm_home)))
    program_files = os.environ.get("ProgramFiles", "C:/Program Files")
    candidates.append(Path(program_files) / "nodejs" / "node.exe")
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        candidates.append(Path(local) / "Programs" / "nodejs" / "node.exe")
    found = _existing(candidates)
    return str(found) if found is not None else None


def _corepack_pnpm() -> Path | None:
    """corepack 安装的 pnpm：它是一份 .cjs，要用 node 启动。"""

    roots: list[Path] = []
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        roots.append(Path(local) / "node" / "corepack" / "v1" / "pnpm")
    roots.append(Path.home() / ".cache" / "node" / "corepack" / "v1" / "pnpm")
    roots.append(Path.home() / "Library" / "Caches" / "node" / "corepack" / "v1" / "pnpm")
    for root in roots:
        if not root.is_dir():
            continue
        # 目录名是版本号，取最高的一个。
        versions = sorted((entry for entry in root.iterdir() if entry.is_dir()), reverse=True)
        for version in versions:
            candidate = version / "bin" / "pnpm.cjs"
            if candidate.is_file():
                return candidate
    return None


def find_pnpm() -> list[str] | None:
    """启动 pnpm 的命令前缀；找不到时返回 None。

    Windows 上 pnpm 是 .cmd，不能直接 exec，因此返回路径交给调用方；corepack 那一份
    是 .cjs，前缀里带上 node。
    """

    override = os.environ.get("SORA_PNPM", "").strip()
    if override:
        return [override]
    on_path = shutil.which("pnpm")
    if on_path:
        return [on_path]
    bundled = _corepack_pnpm()
    if bundled is None:
        return None
    node = find_node()
    if node is None:
        return None
    return [node, str(bundled)]

def pnpm_environment(repo_root: Path) -> dict[str, str]:
    """让 pnpm 与它的生命周期脚本都能找到 node 与 pnpm 的环境变量。

    `pnpm build` 的脚本里又调用 `pnpm cubism:build` 与 `node`，所以只有把 pnpm 的
    路径交给子进程还不够。这台机器上 pnpm 只以 corepack 的 .cjs 形式存在（没有任何
    pnpm.cmd/pnpm.exe），因此这里在仓库内被 gitignore 的 core/dist/bin 下准备一份
    转发脚本，并把 node 目录一起放进 PATH。
    """

    parts: list[str] = []
    overrides: dict[str, str] = {}
    node = find_node()
    if node is not None:
        parts.append(str(Path(node).parent))
    pnpm = find_pnpm()
    if pnpm is not None and len(pnpm) == 2:
        # [node, pnpm.cjs]：生命周期脚本需要能直接叫到 pnpm。
        shim_dir = repo_root / "core" / "dist" / "bin"
        shim_dir.mkdir(parents=True, exist_ok=True)
        shim = shim_dir / "pnpm.cmd"
        # .cmd 只用 ASCII：两个程序路径经环境变量转交。把非 ASCII 路径直接写进
        # 批处理文件时，cmd 按它自己的代码页读文件，用户目录里的中文会变成乱码，
        # node 随后报 "Cannot find module 'C:\Users\...'"（本机实测：把「饶策」
        # 读成了四个 cp437 字符）。环境变量的值按 UTF-16 传递，cmd 展开时不做
        # 解码，所以与代码页无关。换行交给 newline 参数生成 CRLF，避免内容里的
        # "\r\n" 再被翻译一次变成 "\r\r\n"。
        shim.write_text(
            "@echo off\n"
            '"%SORA_PNPM_SHIM_NODE%" "%SORA_PNPM_SHIM_CJS%" %*\n',
            encoding="ascii",
            newline="\r\n",
        )
        parts.append(str(shim_dir))
        overrides = {
            "SORA_PNPM_SHIM_NODE": pnpm[0],
            "SORA_PNPM_SHIM_CJS": pnpm[1],
        }
    existing = os.environ.get("PATH", "")
    if existing:
        parts.append(existing)
    return {"PATH": os.pathsep.join(parts), **overrides}