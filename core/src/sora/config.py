from __future__ import annotations

import base64
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from platformdirs import user_data_dir

if TYPE_CHECKING:
    # These types live in the application layer; importing them for real here
    # would make config depend on the code it configures.
    from sora.application.activity_autonomy import AutonomyPolicy
    from sora.application.activity_budget import BudgetLimits

logger = logging.getLogger(__name__)

APP_NAME = "Sora"
PROTOCOL_V = 1
PROTOCOL_REVISION = 0

# B4 R2 autonomy budget defaults, per scope per local day. Small on purpose:
# a background step that turns out to be buggy should cost a few requests, not
# a month's worth. See autonomy_budget_limits() for the env overrides.
DEFAULT_AUTONOMY_REQUESTS_PER_DAY = 20
DEFAULT_AUTONOMY_INPUT_TOKENS_PER_DAY = 40_000
DEFAULT_AUTONOMY_OUTPUT_TOKENS_PER_DAY = 8_000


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


def _truthy_env(name: str) -> bool:
    """A switch: only the explicit truthy spellings are on, everything else is off."""
    return os.environ.get(name, "").strip().casefold() in {"1", "true", "yes", "on"}


def autonomy_enabled() -> bool:
    """B2: the life heartbeat never starts unless explicitly enabled.

    Read fresh on every startup so enabling is a restart-level decision, not a
    mid-session surprise. Deliberately strict: anything other than the truthy
    spellings is off.
    """
    return _truthy_env("SORA_AUTONOMY_ENABLED")


def slow_reply_notice_s() -> float:
    """Seconds of silence before she says "wait a moment" (audit G-02).

    Zero turns the notice off. The default is 10 s, declared against two
    measurements rather than taste: the gateway's cold first call was measured
    at 13.28 s (so a shorter delay would fire on normal cold starts), and the
    chat timeout is 60 s (so the notice still leaves the user half a minute
    before a failure). This is the WORDS half of "she does not reply 7x24
    instantly"; the schedule/busy half is the deferred-reply path.
    """

    raw = os.environ.get("SORA_SLOW_NOTICE_S", "").strip()
    if not raw:
        return 10.0
    try:
        value = float(raw)
    except ValueError:
        return 10.0
    return max(0.0, min(value, 600.0))


#: The declared default for the private-thought age gate (P-132). It lives at L0 so
#: the application layer imports it DOWNWARD: the gate and the knob must agree on
#: one number, and a constant duplicated in two layers drifts.
INNER_SHARE_MIN_AGE_HOURS = 6


def inner_share_min_age_hours() -> float:
    """How long a private thought must sit before she may offer it (P-132/P-143).

    The product default is 6 hours and it is a DECLARED number, not a measured one
    (see INNER_SHARE_MIN_AGE_HOURS above): a thought recorded ten minutes ago is
    being poured out, not held. The override exists for the browser journeys, which
    cannot wait six hours to reach the accept path -- the same reason
    SORA_PACING=off exists. It never changes the default.
    """

    raw = os.environ.get("SORA_INNER_SHARE_MIN_AGE_HOURS", "").strip()
    if not raw:
        return float(INNER_SHARE_MIN_AGE_HOURS)
    try:
        value = float(raw)
    except ValueError:
        return float(INNER_SHARE_MIN_AGE_HOURS)
    return max(0.0, value)


def sealed_boot_enabled() -> bool:
    """Whether a key-less boot WAITS for the vault unlock instead of proceeding (11.6).

    ON by default since S4. The reason the switch existed at all was the design's
    own falsification condition (§3.D, unknown U1): "if the shell cannot give a
    usable unlock screen while Core is READY but has no store, this plan's UX cost
    assessment fails and the fallback is §3.A". That was measured on 2026-10-19
    (`core/scripts/probe_sealed_window.py` + `shell/e2e/sealed-window.probe.mjs`):
    the user reaches 设置 -> 隐私与保险库, types the password, the same socket is
    then served by the assembled runtime, chat really comes back, and the staged
    conversion lands in that same start (`PLAINTEXT -> ENCRYPTED`,
    `marker_left=False`). Verdict: USABLE-BUT-CONFUSING -- the window is usable;
    what it lacked was the PRESENTATION (W1-W4), and S4 fixes that in the shell.

    So the default flips, and it has to: with the switch off, a privacy vault's
    staged conversion never lands (it defers on every start, because no key exists
    before the engine is built) and an already-encrypted privacy database refuses
    to start at all -- the machine is locked out of its own data.

    `SORA_SEALED_BOOT=0` restores the old behaviour, which is kept for exactly one
    reason: the boot-matrix verifier and the refusal drills need to exercise the
    old path, and a switch that can only be on is not a switch.

    Deliberately in config rather than app: this is a policy read, and the shell
    side (which also needs to know whether the window is expected) must not import
    the composition root to ask.
    """
    explicit = os.environ.get("SORA_SEALED_BOOT", "").strip().casefold()
    if not explicit:
        return True
    return explicit in {"1", "true", "yes", "on"}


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
    path = provider_env_file()
    try:
        # utf-8-sig 而不是 utf-8：PowerShell 的 Set-Content -Encoding UTF8 会写 BOM，
        # 而 json.loads 见到 BOM 直接抛错。表现是文件里明明有密钥、Core 却退回离线，
        # 且没有任何提示——一次真实事故，配置整个被静默忽略。
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError:
        return {}
    except ValueError:
        # 文件在但解析不了：说清楚，否则用户看到的只是「我配了密钥却还是离线」。
        logger.warning(
            "provider config %s is not valid JSON; every provider setting is ignored",
            path,
        )
        return {}
    if not isinstance(raw, dict):
        logger.warning(
            "provider config %s is not a JSON object; every provider setting is ignored",
            path,
        )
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
    override = os.environ.get("SORA_DATA_ROOT", "").strip()
    if override:
        # Same precedence `provider_env_file()` already uses: SORA_DATA_ROOT names
        # the *root*, and data/cache/logs are its siblings. Without this the env
        # override moved only the provider-config lookup while the database stayed
        # in the machine-level root -- so "SORA_DATA_ROOT=<隔离目录> python -m sora"
        # wrote into the real user data and still believed it was sandboxed.
        base = _paths_for_root(Path(override).expanduser().resolve())
    else:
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


def autonomy_policy_from_env() -> AutonomyPolicy:  # type: ignore[name-defined] # noqa: F821
    """B4 R4: the terms under which she may act on her own.

    The ``SORA_AUTONOMY_ENABLED`` switch already gates whether the heartbeat
    exists at all; this policy is the second, finer gate inside it. It exists
    separately because "the heartbeat may run" and "she may spend budget
    unprompted" are different promises, and collapsing them would mean turning
    on reminders also turns on paid background work.

    Hours are read from the environment so a user can widen the window without
    a rebuild, and an unparseable value falls back to the default rather than
    becoming "always allowed".
    """

    from sora.application.activity_autonomy import AutonomyPolicy

    def _hour(name: str, default: int) -> int:
        raw = os.environ.get(name, "").strip()
        if not raw:
            return default
        try:
            value = int(raw)
        except ValueError:
            return default
        return value if 0 <= value <= 23 else default

    return AutonomyPolicy(
        enabled=autonomy_enabled(),
        allowed_start_hour=_hour("SORA_AUTONOMY_START_HOUR", 9),
        allowed_end_hour=_hour("SORA_AUTONOMY_END_HOUR", 22),
    )


def autonomy_budget_limits() -> BudgetLimits:
    """B4 R2: per-day ceilings for one budget scope, env-overridable.

    Defaults are intentionally small. The first paid slice should be cheap to
    be wrong about, and a generous default would mean a bug spends real money
    before anyone noticed the bug. ``SORA_BUDGET_REQUESTS`` /
    ``_INPUT_TOKENS`` / ``_OUTPUT_TOKENS`` raise or lower one dimension each; an
    unparseable or negative value falls back to the default rather than silently
    becoming "unlimited".

    Token counts are estimated, not billed: there is no price table, so these
    cap *volume*, and the ledger marks unmeasured usage as unknown rather than
    zero (design §7).
    """

    from sora.application.activity_budget import BudgetLimits

    def _cap(name: str, default: int) -> int:
        raw = os.environ.get(name, "").strip()
        if not raw:
            return default
        try:
            value = int(raw)
        except ValueError:
            return default
        return value if value >= 0 else default

    return BudgetLimits(
        request_count=_cap("SORA_BUDGET_REQUESTS", DEFAULT_AUTONOMY_REQUESTS_PER_DAY),
        input_tokens=_cap("SORA_BUDGET_INPUT_TOKENS", DEFAULT_AUTONOMY_INPUT_TOKENS_PER_DAY),
        output_tokens=_cap("SORA_BUDGET_OUTPUT_TOKENS", DEFAULT_AUTONOMY_OUTPUT_TOKENS_PER_DAY),
    )


# Chat scope ceilings (F1 guard). Sized against a free-tier flash model so a
# runaway loop (a turn per second at ~10k tokens) hits the cap in minutes,
# while a human day of conversation never notices it. 0 disables one dimension's
# *limit* (the ledger still records the spend).
DEFAULT_CHAT_BUDGET_REQUESTS_PER_DAY = 200
DEFAULT_CHAT_BUDGET_INPUT_TOKENS_PER_DAY = 2_000_000
DEFAULT_CHAT_BUDGET_OUTPUT_TOKENS_PER_DAY = 200_000


def chat_budget_limits() -> BudgetLimits:
    """Per-day ceilings for the chat scope — the user-driven model path.

    Unlike the autonomy budget this one also reads the local provider config
    file, with the same precedence ``openai_settings()`` uses (environment
    first, file fallback): the chat budget only exists when a real gateway is
    configured, and the gateway's settings live in that file. An unparseable
    or negative value falls back to the default rather than silently becoming
    "unlimited"; ``0`` is an explicit off for that dimension's limit.
    """

    from sora.application.activity_budget import BudgetLimits

    file_settings = provider_env_file_settings()

    def _cap(env_name: str, default: int) -> int:
        raw = (os.environ.get(env_name, "") or file_settings.get(env_name, "")).strip()
        if not raw:
            return default
        try:
            value = int(raw)
        except ValueError:
            return default
        return value if value >= 0 else default

    return BudgetLimits(
        request_count=_cap(
            "SORA_CHAT_BUDGET_REQUESTS", DEFAULT_CHAT_BUDGET_REQUESTS_PER_DAY
        ),
        input_tokens=_cap(
            "SORA_CHAT_BUDGET_INPUT_TOKENS", DEFAULT_CHAT_BUDGET_INPUT_TOKENS_PER_DAY
        ),
        output_tokens=_cap(
            "SORA_CHAT_BUDGET_OUTPUT_TOKENS", DEFAULT_CHAT_BUDGET_OUTPUT_TOKENS_PER_DAY
        ),
    )


MEMORY_MIN_CONFIDENCE = 0.45


def memory_min_confidence() -> float:
    """公开知识注入的最低置信度。

    分享内容默认 0.5，来源不明的世界知识 0.35；阈值 0.45 让低置信度的条目
    留在记忆里但不主动进入提示词。
    """

    raw = os.environ.get("SORA_MEMORY_MIN_CONFIDENCE", "").strip()
    if not raw:
        return MEMORY_MIN_CONFIDENCE
    try:
        value = float(raw)
    except ValueError:
        return MEMORY_MIN_CONFIDENCE
    return max(0.0, min(value, 1.0))


def vector_retrieval_enabled() -> bool:
    """陪伴型记忆的向量检索总开关（配置默认关闭，可逆）。

    2026-11-17 决定：向量化对陪伴型 AI 的召回增益有限，记忆以词面 FTS + 时间窗 +
    结构化断言为主。读 SORA_VECTOR_RETRIEVAL，默认关；仅显式 1/true/yes/on 才恢复
    向量通道（embedding 配置保留）。与 SORA_AUTONOMY_ENABLED 同一开关纪律。
    """
    return _truthy_env("SORA_VECTOR_RETRIEVAL")


# 零 Provider 基线：一个都没有配置、也没有连接。这是进程的起始值。
PROVIDER_BASELINE: dict[str, str] = {
    "chat": "disabled",
    "asr": "disabled",
    "tts": "disabled",
    "embedding": "disabled",
    "decision": "disabled",
    "vision": "disabled",
    "omni": "disabled",
}

# 本进程的解析结果。``ports.status.resolve_provider_status`` 是唯一的写入方：
# 它在启动时按当前设置把上面这个基线改写成实际状态，并原地更新这里，
# 这样运行时（检索、索引）读这一个字典就够了，不必每次调用都去读环境变量。
PROVIDER_STATUS: dict[str, str] = dict(PROVIDER_BASELINE)
