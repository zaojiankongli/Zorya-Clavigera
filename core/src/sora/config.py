from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_dir

APP_NAME = "Sora"
PROTOCOL_V = 1
PROTOCOL_REVISION = 0


@dataclass(frozen=True, slots=True)
class AppPaths:
    data: Path
    cache: Path
    logs: Path

    @property
    def db_path(self) -> Path:
        return self.data / "state.db"

    def ensure(self) -> AppPaths:
        self.data.mkdir(parents=True, exist_ok=True)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.logs.mkdir(parents=True, exist_ok=True)
        return self


def default_paths() -> AppPaths:
    # Architecture mandates leaf dirs under one app root:
    # %LOCALAPPDATA%\Sora\{data,cache,logs}
    # platformdirs alone yields different leaf names on Windows.
    root = Path(user_data_dir(APP_NAME, appauthor=False))
    return AppPaths(
        data=root / "data",
        cache=root / "cache",
        logs=root / "logs",
    )


def resolve_paths(
    data_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    log_dir: str | Path | None = None,
) -> AppPaths:
    base = default_paths()
    return AppPaths(
        data=Path(data_dir).resolve() if data_dir else base.data,
        cache=Path(cache_dir).resolve() if cache_dir else base.cache,
        logs=Path(log_dir).resolve() if log_dir else base.logs,
    )


# Zero-provider baseline for M0: nothing is configured or connected.
PROVIDER_STATUS: dict[str, str] = {
    "chat": "disabled",
    "asr": "disabled",
    "tts": "disabled",
    "embedding": "disabled",
    "vision": "disabled",
    "omni": "disabled",
}
