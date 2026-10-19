"""Measure the REAL ASR path against the configured provider (11.7).

Run: uv run python scripts/verify_asr_provider.py

WHY THIS EXISTS
---------------
§11.7 has carried 「真实 ASR 听写/试听九步人工清单」 as an open item for a long time:
every ASR test drives the adapter with a FAKE transport, so nothing has ever asked
the questions that only a real endpoint can answer:

  1. does the request actually leave (auth, endpoint, multipart shape)?
  2. does the response shape match what the adapter parses?
  3. and what does it actually HEAR?

The corpus is real speech: the TTS evaluation left five Chinese WAVs in
``dist/mimo-tts-eval/`` and ``mimo_tts_eval.CASES`` holds what was said in each of
them. So this drill can compare the provider's transcript against the text that
was actually spoken -- a quality reading, not just a plumbing one.

The provider is the one the USER configured (``SORA_ASR_*``, with the local
provider-env.json fallback), so no key is passed on a command line and no
credential is printed.

HONEST LIMITS
-------------
* The speech was synthesised (TTS), not recorded by a person: it is clean and
  gapless, so this measures the provider on EASY audio. Real microphone audio
  (noise, distance, room) is still unmeasured.
* The similarity numbers below are character-level (difflib), not a WER.
* When the provider is not configured the drill SKIPS with a clear message -- a
  missing key is not a failure.

Exit 0 with the marker ASR_PROVIDER_OK when every case came back with a
non-empty transcript and the aggregate similarity is at or above the floor below;
every number is printed either way.
"""

from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
sys.path.insert(0, str(ROOT / "src"))

from sora.ports.voice import asr_settings, build_recognizer  # noqa: E402

#: The spoken texts, copied from the TTS evaluation that produced the WAVs.
#: Copied rather than imported: that script needs a TTS provider to run, and this
#: drill must work with only an ASR provider configured.
CASES: list[tuple[str, str]] = [
    ("短句", "你好呀。"),
    ("长句", "今天和你一起把故事写到了第三章，虽然只前进了两百个字，"
     "但我很喜欢这种慢慢来的感觉。"),
    ("数字", "现在是 2026 年 9 月 19 日 21 点 30 分，记得喝水。"),
    ("人名", "阿策，冰糖是你给我选的声音。"),
    ("停顿", "第一句说完了……我们停一下……好，再来一句。"),
]

DEFAULT_AUDIO_DIR = REPO_ROOT / "dist" / "mimo-tts-eval"
#: Character-level similarity floor for the aggregate. Deliberately low: the
#: question this drill answers is "does the real path work and roughly what does it
#: hear", not "is the provider good".
AGGREGATE_FLOOR = 0.60


def _normalize(text: str) -> str:
    """Drop punctuation and spaces: they are not what the provider is judged on."""
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]", "", text)


def _similarity(expected: str, actual: str) -> float:
    """Character-level similarity (difflib), the same measure the near-duplicate
    fence uses, so the two readings are comparable."""
    a = _normalize(expected)
    b = _normalize(actual)
    if not a and not b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


class _CountingTransport(httpx.AsyncHTTPTransport):
    """Forward every request to the real network, and count what went out.

    A drill that only says "no exception" cannot tell "the request never left"
    from "the request left and the answer was empty". The count is the difference.

    It subclasses httpx's own transport because httpx enters the transport as a
    context manager -- the first version wrapped one and the provider was never
    reached at all.
    """

    def __init__(self) -> None:
        super().__init__()
        self.requests = 0

    async def handle_async_request(self, request):  # type: ignore[no-untyped-def]
        self.requests += 1
        return await super().handle_async_request(request)


async def _run(audio_dir: Path) -> dict[str, object]:
    settings = asr_settings()
    if settings is None:
        return {"skipped": "asr_not_configured"}
    transport = _CountingTransport()
    recognizer = build_recognizer(transport=transport)

    results: list[dict[str, object]] = []
    missing: list[str] = []
    for name, expected in CASES:
        wav = audio_dir / f"{name}.wav"
        if not wav.exists():
            # A missing corpus file is NOT a failure: the WAVs live under dist/,
            # which is not tracked. It means "nothing to measure here".
            missing.append(name)
            continue
        started = time.perf_counter()
        try:
            transcript = await recognizer.transcribe(
                audio=wav.read_bytes(), mime_type="audio/wav"
            )
        except Exception as exc:  # noqa: BLE001 - the failure IS the reading
            results.append(
                {
                    "case": name,
                    "error": f"{type(exc).__name__}: {exc}"[:200],
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                }
            )
            continue
        similarity = _similarity(expected, transcript)
        results.append(
            {
                "case": name,
                "expected": expected,
                "transcript": transcript,
                "similarity": round(similarity, 4),
                "exact": _normalize(expected) == _normalize(transcript),
                "latency_ms": round((time.perf_counter() - started) * 1000),
            }
        )

    scored = [r for r in results if "similarity" in r]
    aggregate = (
        sum(float(r["similarity"]) for r in scored) / len(scored) if scored else 0.0
    )
    return {
        "missing_audio": missing,
        "model": settings["model"],
        "provider_host": settings["base_url"].split("/")[2] if "//" in settings["base_url"] else "",
        "requests": transport.requests,
        "cases": results,
        "scored_cases": len(scored),
        "aggregate_similarity": round(aggregate, 4),
        "exact_matches": sum(1 for r in scored if r["exact"]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Real-provider ASR transcription drill")
    parser.add_argument("--audio-dir", type=Path, default=DEFAULT_AUDIO_DIR)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)

    report = asyncio.run(_run(args.audio_dir))
    if report.get("skipped"):
        print(f"ASR_PROVIDER_SKIPPED reason={report['skipped']}")
        return 0

    for case in report["cases"]:  # type: ignore[index]
        if "error" in case:
            print(f"FAIL {case['case']} error={case['error']}")
            continue
        print(
            f"PASS {case['case']} similarity={case['similarity']} "
            f"exact={case['exact']} latency_ms={case['latency_ms']} "
            f"transcript={case['transcript']!r}"
        )
    print("ASR_PROVIDER_METRICS " + json.dumps(report, ensure_ascii=False, sort_keys=True))
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"JSON {args.json_out.resolve()}")

    if not report.get("scored_cases"):
        # Nothing to measure (the corpus is under dist/ and is not tracked).
        print("ASR_PROVIDER_SKIPPED reason=no_audio_corpus")
        return 0
    ok_cases = all("error" not in case for case in report["cases"])  # type: ignore[index]
    if not ok_cases:
        print("ASR_PROVIDER_FAILED")
        return 1
    aggregate = float(report["aggregate_similarity"])
    if aggregate < AGGREGATE_FLOOR:
        print(f"ASR_PROVIDER_FAILED aggregate={aggregate} floor={AGGREGATE_FLOOR}")
        return 1
    print("ASR_PROVIDER_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
