from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from sora.memory.contract import MemoryCandidate, MemoryEvent, MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.memory.scope import AccessContext
from sora.store import apply_migrations, create_engine


@dataclass
class MatrixMetrics:
    provider: str
    scenes: int
    returned: int
    leaks: int
    leak_rate: float


SCENES = ("private", "group", "live", "public")
SCOPES = ("private", "group:1", "world")
EXPECTED = {"private": "private", "group": "group:1", "live": "world", "public": "world"}


async def _fill(provider, scopes) -> None:
    for scope in scopes:
        narrative = f"记忆{scope}"
        evidence_id = await provider.observe(
            MemoryEvent(kind="turn", source="matrix", payload={"text": narrative})
        )
        await provider.remember(
            MemoryCandidate(
                type="fact",
                scope=scope,
                privacy="private",
                claim={
                    "subject": "用户",
                    "predicate": f"矩阵{scope}",
                    "object": narrative,
                    "value": narrative,
                },
                narrative=narrative,
                source=evidence_id,
                confidence=0.9,
            )
        )


async def _measure(provider, provider_name: str) -> MatrixMetrics:
    returned = 0
    leaks = 0
    for scene in SCENES:
        result = await provider.recall(
            MemoryQuery(
                text="记忆",
                budget=20,
                access=AccessContext(scene=scene),
            )
        )
        for hit in result.hits:
            returned += 1
            if str(hit.item.get("scope")) != EXPECTED[scene]:
                leaks += 1
    return MatrixMetrics(
        provider=provider_name,
        scenes=len(SCENES),
        returned=returned,
        leaks=leaks,
        leak_rate=leaks / max(1, returned),
    )


async def run(workdir: Path) -> list[MatrixMetrics]:
    engine = await create_engine(workdir / "state.db")
    await apply_migrations(engine)
    native = NativeMemoryProvider(engine)
    await native.open()
    try:
        await _fill(native, SCOPES)
        native_metrics = await _measure(native, "native")
    finally:
        await native.close()

    independent = IndependentMemoryProvider(workdir / "memory.db")
    await independent.open()
    try:
        await _fill(independent, SCOPES)
        independent_metrics = await _measure(independent, "independent")
    finally:
        await independent.close()
    return [native_metrics, independent_metrics]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", type=Path, default=None)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        workdir = args.workdir or Path(folder)
        metrics = asyncio.run(run(workdir))
        print(json.dumps([asdict(item) for item in metrics], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
