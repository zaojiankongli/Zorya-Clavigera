from __future__ import annotations

import asyncio
import json

import pytest

from sora.application.bili_cli import BiliCliError, BiliCliVideoSource


def _payload(**overrides):
    data = {
        "bvid": "BV1wtWi6PEjc",
        "title": "情侣肯定要这么涂唇膏啊！",
        "desc": "-",
        "owner": {"mid": 1, "name": "Horror老馒头咯"},
        "duration": 39,
        "ai_summary": "情侣互动中涂唇膏的趣味场景，配以轻快旋律。",
        "transcript": {"source": "subtitle:ai-zh", "text": "♪ 灯光太耀眼 ♪"},
        "frames_sheet": r"C:\frames\sheet.jpg",
        "sheet": r"C:\frames\sheet.jpg",
        "frames": [
            {"time": 2.17, "time_str": "0:02.17", "path": r"C:\frames\f.jpg"}
        ],
        "hot_comments": [{"user": "a", "content": "依旧馒头花卷爱情生活"}],
    }
    data.update(overrides)
    return {"ok": True, "data": data}


def _runner(payload, *, code: int = 0, stderr: str = "", calls=None):
    async def run(argv, timeout_s):
        if calls is not None:
            calls.append((argv, timeout_s))
        return code, json.dumps(payload, ensure_ascii=False), stderr

    return run


@pytest.mark.asyncio
async def test_watch_parses_the_cli_payload(tmp_path) -> None:
    calls: list[tuple[list[str], float]] = []
    source = BiliCliVideoSource(executable="bili", runner=_runner(_payload(), calls=calls))
    video = await source.watch("BV1wtWi6PEjc", frames_dir=str(tmp_path))
    assert video.title == "情侣肯定要这么涂唇膏啊！"
    assert video.owner == "Horror老馒头咯"
    assert video.duration_s == 39
    assert video.ai_summary.startswith("情侣互动")
    assert video.transcript == "♪ 灯光太耀眼 ♪"
    assert video.frames_sheet.endswith("sheet.jpg")
    assert video.frames == ((2.17, "0:02.17", r"C:\frames\f.jpg"),)
    assert video.comments == ("依旧馒头花卷爱情生活",)
    watch_calls = [call for call in calls if call[0][2:4] == ["video", "watch"]]
    frames_calls = [call for call in calls if call[0][2:4] == ["video", "frames"]]
    assert watch_calls and frames_calls
    argv, _timeout = watch_calls[0]
    assert argv[0] == "bili"
    assert argv[1] == "--compact"
    assert argv[4] == "BV1wtWi6PEjc"
    frames_argv = frames_calls[0][0]
    assert "hd" in frames_argv
    assert frames_argv[frames_argv.index("--quality") + 1] == "hd"


@pytest.mark.asyncio
async def test_a_failed_cli_result_carries_its_code(tmp_path) -> None:
    source = BiliCliVideoSource(
        executable="bili",
        runner=_runner(
            {"ok": False, "error": {"code": "invalid_argument", "message": "无法识别的视频 ID"}}
        ),
    )
    with pytest.raises(BiliCliError) as excinfo:
        await source.watch("not-a-video", frames_dir=str(tmp_path))
    assert excinfo.value.code == "bili_cli_failed"
    assert "无法识别" in excinfo.value.detail


@pytest.mark.asyncio
async def test_a_timeout_is_reported_as_its_own_code(tmp_path) -> None:
    async def slow(argv, timeout_s):
        await asyncio.sleep(2.0)
        return 0, json.dumps(_payload()), ""

    source = BiliCliVideoSource(executable="bili", timeout_s=0.05, runner=slow)
    with pytest.raises(BiliCliError) as excinfo:
        await source.watch("BV1wtWi6PEjc", frames_dir=str(tmp_path))
    assert excinfo.value.code == "bili_cli_timeout"


@pytest.mark.asyncio
async def test_a_missing_executable_is_reported(tmp_path) -> None:
    source = BiliCliVideoSource(executable="")
    assert source.available is False
    with pytest.raises(BiliCliError) as excinfo:
        await source.watch("BV1wtWi6PEjc", frames_dir=str(tmp_path))
    assert excinfo.value.code == "bili_cli_missing"


@pytest.mark.asyncio
async def test_a_garbage_stdout_is_rejected(tmp_path) -> None:
    async def garbage(argv, timeout_s):
        return 0, "not json", ""

    source = BiliCliVideoSource(executable="bili", runner=garbage)
    with pytest.raises(BiliCliError) as excinfo:
        await source.watch("BV1wtWi6PEjc", frames_dir=str(tmp_path))
    assert excinfo.value.code == "bili_cli_invalid_response"
