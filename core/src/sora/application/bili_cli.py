# 本地 bili CLI 的读取口：一次调用拿到标题、简介、官方摘要、字幕与高清抽帧。
#
# 这是用户机器上已有的 bili 命令行工具（bili-cli）。它的 video watch 返回视频
# 元信息、B 站官方 AI 摘要、字幕或转写与热评；video frames --quality hd 用
# ffmpeg 从视频本体抽取真实帧并拼成一张图。预览档的缩略图只有 480x270，
# 视觉模型会把漫画分镜看成卡牌；画面描述必须用高清档。
#
# 没有这个可执行文件时不做静默降级：调用方按 available 决定用哪条读取路径。

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: 一次子命令的期限。watch 走接口；frames 要下载视频并跑 ffmpeg，正常八秒左右。
BILI_CLI_TIMEOUT_S = 30.0
#: 默认抽几帧。八帧覆盖开头到结尾，ffmpeg 约八秒，两组画面能读到中段的对话。
BILI_CLI_FRAMES = 8
#: 默认带回几条热评。热评只作辅助，不当作视频内容。
BILI_CLI_COMMENTS = 3
#: 交回模型的摘要上限。
BILI_CLI_SUMMARY_CHARS = 800

Runner = Callable[[list[str], float], Awaitable[tuple[int, str, str]]]


class BiliCliError(RuntimeError):
    """bili CLI 调用失败。code 是闭词汇，不拼接上游原文。"""

    def __init__(self, code: str, *, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class BiliCliVideo:
    """一次读取的结果。"""

    bvid: str
    title: str
    description: str
    owner: str
    duration_s: int
    ai_summary: str
    transcript: str
    frames_sheet: str
    frames: tuple[tuple[float, str, str], ...]
    comments: tuple[str, ...]


def _default_executable() -> str:
    found = shutil.which("bili")
    if found:
        return found
    candidate = Path.home() / ".local" / "Bin" / "bili.exe"
    return str(candidate) if candidate.is_file() else ""


def _subprocess_env() -> dict[str, str]:
    """给 bili CLI 的子进程补上 ffmpeg 查找路径。

    Core 由启动脚本拉起，PATH 里未必有 WinGet 的 Links 目录；bili 的
    video frames --quality hd 调 ffmpeg，找不到时只回空帧。把常见安装位置
    补在 PATH 前面，bili 自己就能找到。
    """

    env = os.environ.copy()
    current = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    found = shutil.which("ffmpeg")
    extra: list[str] = []
    if found:
        extra.append(str(Path(found).parent))
    local = env.get("LOCALAPPDATA")
    if local:
        extra.append(str(Path(local) / "Microsoft" / "WinGet" / "Links"))
    for base in (env.get("ProgramFiles"), env.get("ProgramFiles(x86)")):
        if base:
            extra.append(str(Path(base) / "ffmpeg" / "bin"))
    ordered = [p for p in extra if Path(p).is_dir() and p not in current]
    env["PATH"] = os.pathsep.join(ordered + current)
    return env


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


async def _run_subprocess(argv: list[str], timeout_s: float) -> tuple[int, str, str]:
    process = await asyncio.create_subprocess_exec(
        *argv,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_subprocess_env(),
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_s)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise
    except asyncio.CancelledError:
        process.kill()
        await process.wait()
        raise
    return (
        int(process.returncode or 0),
        stdout.decode("utf-8", errors="replace"),
        stderr.decode("utf-8", errors="replace"),
    )


class BiliCliVideoSource:
    """bili CLI 的读取口。runner 是测试与服务共用的调用缝。"""

    def __init__(
        self,
        executable: str | None = None,
        *,
        timeout_s: float = BILI_CLI_TIMEOUT_S,
        runner: Runner | None = None,
    ) -> None:
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        self._executable = executable if executable is not None else _default_executable()
        self._timeout_s = timeout_s
        self._runner = runner or _run_subprocess

    @property
    def available(self) -> bool:
        return bool(self._executable)

    @property
    def executable(self) -> str:
        return self._executable

    async def _payload(self, argv: list[str]) -> dict[str, Any]:
        try:
            # runner 自己按 timeout_s 结束子进程；外层的宽限一秒是给自定义
            # runner 的兜底，保证调用一定在有限时间内返回。
            code, stdout, stderr = await asyncio.wait_for(
                self._runner(argv, self._timeout_s), timeout=self._timeout_s + 1.0
            )
        except TimeoutError as exc:
            raise BiliCliError("bili_cli_timeout") from exc
        except OSError as exc:
            logger.warning("bili CLI launch failed: %s", type(exc).__name__)
            raise BiliCliError("bili_cli_missing") from exc
        if code != 0 and not stdout.strip():
            logger.warning("bili CLI exited %s: %s", code, stderr.strip()[:300])
            raise BiliCliError("bili_cli_failed", detail=_clean(stderr)[:200])
        try:
            payload = json.loads(stdout)
        except ValueError as exc:
            raise BiliCliError("bili_cli_invalid_response") from exc
        if not isinstance(payload, dict):
            raise BiliCliError("bili_cli_invalid_response")
        if not payload.get("ok"):
            error = payload.get("error")
            detail = ""
            if isinstance(error, dict):
                detail = _clean(error.get("message"))[:200]
            raise BiliCliError("bili_cli_failed", detail=detail)
        data = payload.get("data")
        if not isinstance(data, dict):
            raise BiliCliError("bili_cli_invalid_response")
        return data

    async def watch(
        self,
        video_id: str,
        *,
        frames: int = BILI_CLI_FRAMES,
        comments: int = BILI_CLI_COMMENTS,
        frames_dir: str,
    ) -> BiliCliVideo:
        """读一条视频。video_id 是 BV 号或 av 号。"""

        if not self._executable:
            raise BiliCliError("bili_cli_missing")
        watch_argv = [
            self._executable,
            "--compact",
            "video",
            "watch",
            video_id,
            "--frames",
            "0",
            "--comments",
            str(min(comments, 20)),
        ]
        out_dir = frames_dir
        frames_argv = [
            self._executable,
            "--compact",
            "video",
            "frames",
            video_id,
            "-n",
            str(frames),
            "--quality",
            "hd",
            "--out",
            out_dir,
        ]
        watch_task = asyncio.create_task(self._payload(watch_argv))
        frames_task = asyncio.create_task(self._payload(frames_argv))
        watch_data: dict[str, Any] | None = None
        try:
            watch_data = await watch_task
        except BiliCliError:
            frames_task.cancel()
            raise
        except asyncio.CancelledError:
            watch_task.cancel()
            frames_task.cancel()
            raise
        try:
            frames_data = await frames_task
        except Exception as exc:  # noqa: BLE001 - 画面抽取失败时仍返回文字
            logger.warning("bili frames failed: %s", type(exc).__name__)
            frames_data = {}
        except asyncio.CancelledError:
            frames_task.cancel()
            raise
        sheet = str(frames_data.get("sheet") or "")
        frame_rows = frames_data.get("frames")
        frame_times: list[tuple[float, str, str]] = []
        if isinstance(frame_rows, list):
            for row in frame_rows:
                if not isinstance(row, dict):
                    continue
                try:
                    when = float(row.get("time") or 0.0)
                except (TypeError, ValueError):
                    # 时间戳缺失或格式异常的帧只跳过该帧，其余帧仍可用。
                    continue
                frame_times.append(
                    (
                        when,
                        _clean(row.get("time_str")) or f"{when:.1f}s",
                        str(row.get("path") or ""),
                    )
                )
        if not sheet:
            sheet = str(watch_data.get("frames_sheet") or "")
        transcript = watch_data.get("transcript")
        if isinstance(transcript, dict):
            transcript_text = str(transcript.get("text") or "")
        else:
            transcript_text = str(transcript or "")
        comments_rows = watch_data.get("hot_comments")
        comments_out: list[str] = []
        if isinstance(comments_rows, list):
            for row in comments_rows:
                if isinstance(row, dict):
                    content = _clean(row.get("content"))
                    if content:
                        comments_out.append(content)
        owner = watch_data.get("owner")
        return BiliCliVideo(
            bvid=str(watch_data.get("bvid") or ""),
            title=_clean(watch_data.get("title")),
            description=_clean(watch_data.get("desc")),
            owner=_clean(owner.get("name") if isinstance(owner, dict) else ""),
            duration_s=int(watch_data.get("duration") or 0),
            ai_summary=_clean(watch_data.get("ai_summary")),
            transcript=transcript_text,
            frames_sheet=sheet,
            frames=tuple(frame_times),
            comments=tuple(comments_out),
        )


__all__ = [
    "BILI_CLI_COMMENTS",
    "BILI_CLI_FRAMES",
    "BILI_CLI_SUMMARY_CHARS",
    "BILI_CLI_TIMEOUT_S",
    "BiliCliError",
    "BiliCliVideo",
    "BiliCliVideoSource",
]
