from __future__ import annotations

import base64
import json
import os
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


def provider_env_file() -> Path:
    """Local provider config shared with the shell (core_process.rs).

    Same precedence as the shell's data_root(): SORA_DATA_ROOT wins, then the
    per-user app-data directory. Secrets belong here (or in real env vars),
    never in the registry where every process on the machine can read them.
    """
    root = os.environ.get("SORA_DATA_ROOT", "")
    if root:
        return Path(root) / "config" / "provider-env.json"
    return Path(user_data_dir(APP_NAME, appauthor=False)) / "config" / "provider-env.json"


# Secret names are encrypted at rest with DPAPI (current user); the same
# pattern drives secret redaction in evaluation reports.
def is_provider_secret_name(name: str) -> bool:
    upper = name.upper()
    return any(marker in upper for marker in ("KEY", "TOKEN", "SECRET", "PASSWORD"))


def encode_provider_secret(value: str) -> dict[str, str]:
    """Wrap a secret value as a DPAPI blob for the shared config format."""
    from sora.continuity.vault import dpapi_protect_current_user

    blob = dpapi_protect_current_user(value.encode("utf-8"))
    return {"dpapi": base64.b64encode(blob).decode("ascii")}


def _decode_provider_value(raw: object) -> str | None:
    if isinstance(raw, str):
        return raw.strip() or None
    if isinstance(raw, dict):
        blob = raw.get("dpapi")
        if not isinstance(blob, str) or not blob:
            return None
        if os.name != "nt":
            return None  # encrypted on Windows; fail closed elsewhere
        from sora.continuity.vault import dpapi_unprotect_current_user

        try:
            decoded = dpapi_unprotect_current_user(base64.b64decode(blob))
        except Exception:
            return None  # wrong user or corrupted blob: drop, never crash
        return decoded.decode("utf-8").strip() or None
    return None


def provider_env_file_settings() -> dict[str, str]:
    """Values from the local provider config file (secrets DPAPI-decrypted).

    Fallback source for provider settings: environment variables stay primary
    (the shell injects decrypted values into Core at spawn), so scripts and
    embedded runs resolve the same values without a registry entry. Missing or
    malformed file yields {} — callers fail closed to disabled.
    """
    try:
        raw = json.loads(provider_env_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key, value in raw.items():
        if not (isinstance(key, str) and key.startswith("SORA_")):
            continue
        decoded = _decode_provider_value(value)
        if decoded:
            out[key] = decoded
    return out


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
