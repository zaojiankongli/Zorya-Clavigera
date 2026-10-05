"""Real-model full-stack smoke: streaming + persistence + cancel discipline.

Provider settings resolve from the environment first, then from the local
provider config file the settings page writes (same fallback the rest of the
project uses), so this runs with either:
  SORA_MODEL_PROFILE=openai-compatible-default
  SORA_OPENAI_API_KEY=...
  SORA_OPENAI_BASE_URL=...        (e.g. https://dashscope.aliyuncs.com/compatible-mode/v1)
  SORA_OPENAI_MODEL=...           (e.g. qwen-flash)

The key is never written to disk or printed by this script; it is re-exported into
this process's environment so the spawned Core inherits it the way it inherits the
shell's allowlist injection.
Usage: uv run python scripts/realmodel_smoke.py
"""

from __future__ import annotations

import asyncio
import contextlib  # noqa: F401  (kept for parity with soak plumbing)
import json
import os
import shutil
import sys
import time
from pathlib import Path
from tempfile import mkdtemp
from typing import Any

from sora.runtime.soak import _CoreProc  # reuse the spawn/READY plumbing


async def _read(ws: Any, sink: dict[str, Any]) -> None:
    """Consume events for one turn; records ack/deltas/terminal state in sink."""
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=60)
        msg = json.loads(raw)
        mtype = msg.get("type")
        payload = msg.get("payload", {})
        if mtype == "error":
            raise RuntimeError(f"core error: {payload.get('message')}")
        if mtype == "conversation.ack":
            sink["conversation_id"] = payload.get("conversation_id") or sink.get(
                "conversation_id"
            )
            sink["run_id"] = payload.get("run_id")
        elif mtype == "conversation.delta":
            sink.setdefault("deltas", []).append(
                {
                    "run_id": payload.get("run_id"),
                    "text": payload.get("text", ""),
                    "done": payload.get("done"),
                }
            )
        elif mtype == "conversation.run_state":
            status = payload.get("status")
            if status in ("complete", "error", "cancelled", "unknown"):
                sink.setdefault("terminals", []).append(status)
                if status in ("cancelled", "unknown", "error"):
                    return
        elif mtype == "conversation.message" and payload.get("role") == "assistant":
            sink["assistant_text"] = payload.get("content", "")
        elif mtype == "tool.result":
            sink.setdefault("tool_results", []).append(payload)
        # success turns end with delta(done=True) followed by the assistant
        # conversation.message; exit only when both are in hand
        if mtype == "conversation.delta" and payload.get("done"):
            sink["done"] = True
        if sink.get("done") and "assistant_text" in sink:
            return


async def _turn(
    ws: Any,
    text: str,
    conversation_id: str | None,
    *,
    cancel_after_ack: bool,
) -> dict[str, Any]:
    sink: dict[str, Any] = {}
    await ws.send(
        json.dumps(
            {
                "v": 1,
                "revision": 0,
                "type": "conversation.send",
                "payload": {"conversation_id": conversation_id, "text": text},
            }
        )
    )
    if cancel_after_ack:
        # wait for ack only, then cancel
        while "run_id" not in sink:
            await _read_ack(ws, sink)
        await ws.send(
            json.dumps(
                {
                    "v": 1,
                    "revision": 0,
                    "type": "conversation.cancel",
                    "payload": {"run_id": sink["run_id"]},
                }
            )
        )
    await _read(ws, sink)
    if cancel_after_ack:
        # cancel emits a terminal twice (cancel() + task's except branch);
        # drain leftovers of this run so the next turn starts clean
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=0.5)
            except TimeoutError:
                break
            msg = json.loads(raw)
            mtype = msg.get("type")
            payload = msg.get("payload", {})
            if mtype == "conversation.run_state" and payload.get("status") in (
                "cancelled",
                "unknown",
            ):
                sink.setdefault("terminals", []).append(payload.get("status"))
                continue
            if mtype == "conversation.delta" and payload.get("done"):
                sink.setdefault("deltas", []).append(
                    {
                        "run_id": payload.get("run_id"),
                        "text": payload.get("text", ""),
                        "done": True,
                    }
                )
                continue
            break
    return sink


async def _read_ack(ws: Any, sink: dict[str, Any]) -> None:
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=60)
        msg = json.loads(raw)
        if msg.get("type") == "conversation.ack":
            sink["conversation_id"] = msg["payload"].get("conversation_id")
            sink["run_id"] = msg["payload"].get("run_id")
            return


def _remove_data_dir(path: Path) -> None:
    """Best-effort cleanup that refuses to hide a real leftover.

    Windows can still hold the just-closed Core's db handle, so one rmtree is not
    enough; but swallowing every failure would leave a 2.4 MB state.db directory
    in the repository with the run printing only OK. Retry, then say so out loud.
    """

    for attempt in range(5):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        time.sleep(0.2 * (attempt + 1))
    print(f"REALMODEL_SMOKE_LEFTOVER_DIR {path}", file=sys.stderr)


async def main() -> int:
    from sora.ports.model_profiles import active_profile_id, openai_settings

    profile = active_profile_id()
    settings = openai_settings()
    if profile != "openai-compatible-default" or settings is None:
        print(
            "FAIL set SORA_MODEL_PROFILE=openai-compatible-default and an OpenAI-compatible "
            "key (environment SORA_OPENAI_API_KEY or the local provider config file)",
            file=sys.stderr,
        )
        return 1

    # Core inherits this process's environment and reads the provider file relative to
    # its own --data-dir, so a temp data root would silently drop the user's config.
    # Re-exporting the resolved values here is what makes the file fallback reach Core.
    os.environ["SORA_MODEL_PROFILE"] = profile
    os.environ["SORA_OPENAI_API_KEY"] = settings["api_key"]
    os.environ["SORA_OPENAI_BASE_URL"] = settings["base_url"]
    os.environ["SORA_OPENAI_MODEL"] = settings["model"]

    import websockets

    data_dir = os.environ.get("SORA_SMOKE_DATA_DIR") or None
    owns_dir = data_dir is None
    if not owns_dir:
        Path(data_dir).mkdir(parents=True, exist_ok=True)
    smoke_dir = Path(data_dir) if data_dir else Path(mkdtemp(prefix="sora-realmodel-"))
    core = _CoreProc(smoke_dir, sys.executable)
    report: dict[str, object] = {"profile": profile, "model": settings["model"]}
    try:
        core.start()
        async with websockets.connect(f"ws://127.0.0.1:{core.port}/ws") as ws:
            await ws.send(
                json.dumps(
                    {"v": 1, "revision": 0, "type": "auth", "payload": {"token": core.token}}
                )
            )
            ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=60))
            assert ack.get("type") == "hello.ack", ack

            # T1: real streaming turn
            t1 = await _turn(
                ws,
                "用两句话介绍你自己，并说明你这次是联网回答的。",
                None,
                cancel_after_ack=False,
            )
            deltas = t1.get("deltas", [])
            text = t1.get("assistant_text", "")
            report["t1_chunks"] = len([d for d in deltas if d["text"]])
            report["t1_chars"] = len(text)
            report["t1_offline_canned"] = "离线模式" in text
            report["t1_gateway_error"] = ("模型网关错误" in text) or ("无法连接" in text)
            report["t1_ok"] = (
                report["t1_chunks"] >= 2
                and len(text) > 0
                and not report["t1_offline_canned"]
                and not report["t1_gateway_error"]
            )
            report["t1_text_head"] = text[:60]

            # T2: persistence via snapshot
            await ws.send(
                json.dumps({"v": 1, "revision": 0, "type": "core.snapshot", "payload": {}})
            )
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=60)
                msg = json.loads(raw)
                if msg.get("type") == "core.snapshot_state":
                    break
            report["t2_snapshot_messages"] = len(msg["payload"].get("messages") or [])
            report["t2_ok"] = report["t2_snapshot_messages"] >= 2

            # T3: cancel discipline — long answer cancelled after ack; retry a
            # few times because a short generation may finish before the cancel
            # lands (reported honestly if it never catches mid-stream)
            t3: dict[str, Any] = {}
            for attempt in range(3):
                t3 = await _turn_long_cancelled(ws, t1.get("conversation_id"), attempt)
                if any(s in ("cancelled", "unknown") for s in t3.get("terminals", [])):
                    break
            report["t3_attempts"] = attempt + 1
            report["t3_terminals"] = t3.get("terminals", [])
            report["t3_cancelled"] = any(
                s in ("cancelled", "unknown") for s in t3.get("terminals", [])
            )

            # T4: after cancel, a fresh turn streams normally and only its own run's
            # deltas appear (cancel must not leak stale output into later turns)
            t4 = await _turn(
                ws,
                "回到正题：一句话说明取消后你不会继续上一段输出。",
                t3.get("conversation_id"),
                cancel_after_ack=False,
            )
            stale = [
                d
                for d in t4.get("deltas", [])
                if t3.get("run_id") and d["run_id"] == t3.get("run_id")
            ]
            report["t4_stale_deltas"] = len(stale)
            report["t4_delta_count"] = len(t4.get("deltas", []))
            report["t4_has_text"] = bool(t4.get("assistant_text"))
            report["t4_text_head"] = (t4.get("assistant_text") or "")[:60]
            report["t4_run_id_seen"] = bool(t4.get("run_id"))
            report["t4_ok"] = (
                len(t4.get("deltas", [])) >= 1 and not stale and bool(t4.get("assistant_text"))
            )

            # T5: memory -> persona -> real model loop. A stated fact in one turn
            # must surface in a later turn via the assertion slot of the persona.
            conv = t4.get("conversation_id")
            await _turn(ws, "我叫阿策，请记住这个名字。", conv, cancel_after_ack=False)
            t5 = await _turn(ws, "只回答我的名字，三个字以内。", conv, cancel_after_ack=False)
            t5_text = t5.get("assistant_text") or ""
            report["t5_text_head"] = t5_text[:40]
            report["t5_ok"] = "阿策" in t5_text

            # T6: model-initiated tool loop (notify is auto-executed, result fed
            # back to the model for the final answer)
            t6 = await _turn(
                ws,
                "请调用工具 notify 给我发一条标题为「喝水」、正文为「该喝水了」的通知，"
                "等工具执行完再告诉我它成功了吗。",
                conv,
                cancel_after_ack=False,
            )
            results = t6.get("tool_results") or []
            report["t6_tool_results"] = [
                {"state": r.get("state"), "logged": (r.get("result") or {}).get("logged")}
                for r in results
            ]
            t6_text = t6.get("assistant_text") or ""
            report["t6_text_head"] = t6_text[:60]
            report["t6_ok"] = bool(results) and all(
                r.get("state") == "succeeded" for r in results
            )
            report["t6_offline_claim"] = "离线" in t6_text
        ok = all(
            report[k]
            for k in ("t1_ok", "t2_ok", "t3_cancelled", "t4_ok", "t5_ok", "t6_ok")
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print("REALMODEL_SMOKE_OK" if ok else "REALMODEL_SMOKE_FAIL")
        return 0 if ok else 1
    finally:
        core.stop()
        if owns_dir:
            _remove_data_dir(smoke_dir)


async def _turn_long_cancelled(
    ws: Any, conversation_id: str | None, attempt: int
) -> dict[str, Any]:
    prompts = [
        "请写一段三百字以上的短文，介绍你理想中的一次共同阅读。",
        "再写一段四百字以上的短文，描述一个安静的雨夜我们一起整理旧照片。",
        "请写五百字左右的散文，主题是「搬家那天她记得的所有小事」。",
    ]
    return await _turn(
        ws,
        prompts[min(attempt, len(prompts) - 1)],
        conversation_id,
        cancel_after_ack=True,
    )


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
