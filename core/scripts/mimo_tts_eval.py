"""MiMo TTS Chinese evaluation (M3): short/long/numbers/names/pauses.

Reads SORA_MIMO_API_KEY from the environment (never persisted). Synthesizes
the fixed case set with the 冰糖 voice, measures per-call latency, discovers
the actual PCM sample rate via a wav-format probe, and writes playable WAV
files so a human can judge quality (the machine only verifies structure).

Usage:
  SORA_MIMO_API_KEY=... uv run python scripts/mimo_tts_eval.py [--out DIR]
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import sys
import time
import wave
from pathlib import Path

from sora.ports.voice import build_synthesizer

CASES: list[tuple[str, str]] = [
    ("短句", "你好呀。"),
    ("长句", "今天和你一起把故事写到了第三章，虽然只前进了两百个字，"
             "但我很喜欢这种慢慢来的感觉。"),
    ("数字", "现在是 2026 年 9 月 19 日 21 点 30 分，记得喝水。"),
    ("人名", "阿策，冰糖是你给我选的声音。"),
    ("停顿", "第一句说完了……我们停一下……好，再来一句。"),
]


async def _probe_sample_rate() -> int | None:
    """One wav-format call to read the authoritative sample rate from the header."""
    import httpx

    from sora.ports.voice import mimo_settings

    s = mimo_settings()
    if s is None:
        return None
    payload = {
        "model": s["model"],
        "modalities": ["text", "audio"],
        "audio": {"voice": s["voice"], "format": "wav"},
        "messages": [{"role": "assistant", "content": "采样率探测。"}],
    }
    headers = {"Authorization": f"Bearer {s['api_key']}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(s["base_url"].rstrip("/") + "/chat/completions",
                                 json=payload, headers=headers)
    if resp.status_code != 200:
        return None
    audio = (resp.json().get("choices") or [{}])[0].get("message", {}).get("audio") or {}
    data = audio.get("data")
    if not data:
        return None
    raw = base64.b64decode(data)
    if len(raw) < 44 or raw[:4] != b"RIFF":
        return None
    return int.from_bytes(raw[24:28], "little")


async def main_async(out_dir: Path) -> int:
    syn = build_synthesizer("mimo-tts-template")
    if syn.profile_id == "disabled":
        print("FAIL set SORA_MIMO_API_KEY", file=sys.stderr)
        return 1

    rate = await _probe_sample_rate()
    print(f"sample rate (from wav probe): {rate}")

    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {"profile": syn.profile_id, "sample_rate": rate, "cases": []}
    ok = True
    for name, text in CASES:
        t0 = time.monotonic()
        try:
            pcm = await syn.synthesize(text=text)
            err = None
        except Exception as exc:  # noqa: BLE001
            pcm, err = b"", str(exc)
        latency_ms = int((time.monotonic() - t0) * 1000)
        duration_s = round(len(pcm) / 2 / rate, 2) if (pcm and rate) else None
        wav_path = None
        if pcm and rate:
            wav_path = out_dir / f"{name}.wav"
            with wave.open(str(wav_path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(pcm)
        case = {
            "case": name,
            "chars": len(text),
            "latency_ms": latency_ms,
            "pcm_bytes": len(pcm),
            "duration_s": duration_s,
            "wav": str(wav_path) if wav_path else None,
            "error": err,
        }
        report["cases"].append(case)
        print(json.dumps(case, ensure_ascii=False))
        if err or not pcm:
            ok = False

    report["ok"] = ok and len(report["cases"]) == len(CASES)
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("MIMO_TTS_EVAL_OK" if report["ok"] else "MIMO_TTS_EVAL_FAIL")
    return 0 if report["ok"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="MiMo TTS Chinese evaluation")
    parser.add_argument("--out", type=Path,
                        default=Path(__file__).resolve().parents[2] / "dist" / "mimo-tts-eval")
    args = parser.parse_args()
    return asyncio.run(main_async(args.out))


if __name__ == "__main__":
    sys.exit(main())
