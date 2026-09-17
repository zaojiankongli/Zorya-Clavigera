from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_dir

APP_NAME = "Sora"
PROTOCOL_V = 1
PROTOCOL_REVISION = 0


@dataclass(frozen=True, slots=True)
class AppPaths:
    root: Path
    data: Path
    cache: Path
    logs: Path
    objects: Path
    resources: Path
    staging: Path
    backups: Path

    @property
    def db_path(self) -> Path:
        return self.data / "state.db"

    @property
    def vault_path(self) -> Path:
        return self.data / "vault.json"

    def ensure(self) -> AppPaths:
        for path in (
            self.root,
            self.data,
            self.cache,
            self.logs,
            self.objects,
            self.resources,
            self.staging,
            self.backups,
        ):
            path.mkdir(parents=True, exist_ok=True)
        return self


def _paths_for_root(root: Path) -> AppPaths:
    return AppPaths(
        root=root,
        data=root / "data",
        cache=root / "cache",
        logs=root / "logs",
        objects=root / "objects",
        resources=root / "resources",
        staging=root / "staging",
        backups=root / "backups",
    )


def default_paths() -> AppPaths:
    # Architecture: %LOCALAPPDATA%\Sora\{data,objects,resources,cache,staging,backups,logs}
    root = Path(user_data_dir(APP_NAME, appauthor=False))
    return _paths_for_root(root)


def resolve_paths(
    data_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    log_dir: str | Path | None = None,
) -> AppPaths:
    if data_dir:
        # data-dir is the data leaf; siblings live under its parent root.
        data = Path(data_dir).resolve()
        root = data.parent if data.name.lower() == "data" else data
        base = _paths_for_root(root)
        return AppPaths(
            root=base.root,
            data=data,
            cache=Path(cache_dir).resolve() if cache_dir else base.cache,
            logs=Path(log_dir).resolve() if log_dir else base.logs,
            objects=base.objects,
            resources=base.resources,
            staging=base.staging,
            backups=base.backups,
        )
    base = default_paths()
    return AppPaths(
        root=base.root,
        data=base.data,
        cache=Path(cache_dir).resolve() if cache_dir else base.cache,
        logs=Path(log_dir).resolve() if log_dir else base.logs,
        objects=base.objects,
        resources=base.resources,
        staging=base.staging,
        backups=base.backups,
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
