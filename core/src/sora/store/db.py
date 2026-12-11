from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

logger = logging.getLogger(__name__)


class PlaintextDatabaseWithKeyError(RuntimeError):
    """A page key is configured, but the database on disk is unencrypted.

    11.6. `SORA_DB_KEY` is the documented explicit override, and every existing
    install starts as plaintext, so this combination is reachable by doing the
    documented thing. It cannot work: SQLCipher authenticates page 1 before
    anything else, and a plaintext page fails that check -- the driver reports
    `file is not a database`, which tells a user nothing they can act on.

    Raised BEFORE the engine is built so the failure is a named condition with
    an explanation, not a codec traceback from inside a worker thread.

    Deliberately a refusal, not an automatic conversion: rewriting every page of
    a live database (and its -wal) is a migration that must survive interruption,
    and a half-converted database is far worse than one that declined to start.
    Unsetting the key is always recoverable; a torn conversion is not.
    """


class EncryptedDatabaseWithoutKeyError(RuntimeError):
    """The database on disk is encrypted, but no page key is available yet.

    11.6. Measured 2026-10-18 with real boots: after a conversion, starting Core
    without the key fails inside the codec with ``file is not a database`` and exit
    code 1 -- a traceback that names neither the cause nor the fix. The cause is
    structural: ``open_store`` builds the engine BEFORE the vault is constructed, so
    a vault-derived key cannot exist at that moment.

    Measured again, and this is the part that matters for the message: a CONVENIENCE
    vault does not rescue it either. The vault would unlock automatically via DPAPI,
    but it is still constructed later, so a machine that holds the key cannot boot
    its own encrypted database. Saying "a convenience vault unlocks automatically"
    therefore described a remedy that does not work -- the wording now says so
    instead of implying one.

    Raised before the engine is built, for the same reason as
    :class:`PlaintextDatabaseWithKeyError`: a named condition with an explanation
    beats a codec traceback. It is a refusal, not a fallback -- opening an encrypted
    file as plaintext would either fail later anyway or, worse, look like an empty
    database and invite a "recover" that overwrites it.
    """


class DatabaseKeyRejectedError(RuntimeError):
    """A page key is configured, the file IS encrypted, and that key does not open it.

    11.6 / U9. Two key SOURCES exist and the newer one wins silently: the vault
    resolver registered by VaultService, then the documented SORA_DB_KEY override
    (measured by ``probe_key_source_conflict.py``: with both present and different,
    ``_db_key()`` returns the vault key and the environment key is ignored with no
    log line). A database encrypted under one source and opened with the other is
    reachable by following the docs -- e.g. convert with SORA_DB_KEY, later create
    a convenience vault, restart -- and the codec answer was ``file is not a
    database`` from a worker thread: 36 frames, no cause, no remedy.

    Raised BEFORE the engine is built, like its two siblings, so the operator gets
    a named condition instead of a codec traceback. It is deliberately a refusal:
    guessing which of the two keys the file wants would mean opening it twice and
    silently switching key sources, which is a product decision (U9), not a fix.

    The message says "or the file is damaged" because a wrong key and a damaged
    page 1 are indistinguishable at this layer; claiming certainty would be false.
    """

class SchemaTooNewError(RuntimeError):
    """The database is a LATER generation than this binary understands.

    11.10's 「旧二进制拒写新库」. Without this, an older binary opens a
    newer database, sees no *missing* migration (the check was one-way: "ids
    I know that the db lacks"), and writes happily into columns its code has
    never heard of -- while believing itself up to date.

    The message names both generations and lists the ids it does not
    recognise, so an operator can see WHAT is new rather than only that
    something is.
    """

    def __init__(self, *, db_generation: str, binary_generation: str, unknown: list[str]) -> None:
        self.db_generation = db_generation
        self.binary_generation = binary_generation
        self.unknown = unknown
        shown = ", ".join(unknown[:5]) + ("…" if len(unknown) > 5 else "")
        super().__init__(
            f"database schema is newer than this build: db is at {db_generation}, "
            f"this build knows up to {binary_generation}. "
            f"unknown migrations: {shown or '(none named)'}. "
            "Upgrade the application; this build will not write to this database."
        )

INITIAL_MIGRATION_ID = "0001_initial"
ASSETS_MIGRATION_ID = "0002_assets"
CONVERSATION_MIGRATION_ID = "0004_conversation"
COGNITION_MIGRATION_ID = "0005_cognition"
ENTITY_ATTENTION_MIGRATION_ID = "0006_entity_attention"
ACTIVITY_MIGRATION_ID = "0007_activity_agreements"
EMBEDDING_MIGRATION_ID = "0008_embedding_outbox"
EMOTION_MIGRATION_ID = "0009_appraisal_emotion"
SELF_REL_MIGRATION_ID = "0010_self_relationship"
GOALS_MIGRATION_ID = "0011_goals_decision"
TEMPORAL_MIGRATION_ID = "0012_temporal_ritual"
SIM_MIGRATION_ID = "0013_simulation"
INNER_MIGRATION_ID = "0014_inner_life"
CULTURE_MIGRATION_ID = "0015_shared_culture"
WORLD_MIGRATION_ID = "0016_world_learning"
SKILL_MIGRATION_ID = "0017_skill_growth"
REFLECT_MIGRATION_ID = "0018_reflection_retention"
CARE_ID_MIGRATION_ID = "0019_care_identity"
MEMORY_CONTINUITY_MIGRATION_ID = "0020_memory_continuity"
COGNITIVE_COMMIT_MIGRATION_ID = "0021_cognitive_commit"
EPISODE_SHARED_HISTORY_MIGRATION_ID = "0022_episode_shared_history"
PROSPECTIVE_INTENT_MIGRATION_ID = "0023_prospective_intent"
HOTPATH_INDEX_MIGRATION_ID = "0024_hotpath_indexes"
ASSERTION_SALIENCE_MIGRATION_ID = "0025_assertion_salience"
SHARED_PROJECT_LIFECYCLE_MIGRATION_ID = "0026_shared_project_lifecycle"
PROJECT_SOURCE_PROPAGATION_MIGRATION_ID = "0027_project_source_propagation"
INITIATIVE_SURFACE_GATE_MIGRATION_ID = "0028_initiative_surface_gate"
JOINT_ATTENTION_MIGRATION_ID = "0029_joint_attention_copresence"
COMPANION_PROJECT_MIGRATION_ID = "0031_companion_project_owner"
SHARED_ACTIVITY_MIGRATION_ID = "0030_shared_activity"
ACTIVITY_STEP_RUNTIME_MIGRATION_ID = "0032_activity_step_runtime"
STEP_CATCHUP_INDEX_MIGRATION_ID = "0033_step_catchup_index"
AUTONOMY_CONFIG_MIGRATION_ID = "0034_autonomy_config_ledger"
REFLECTION_PROVISIONAL_MIGRATION_ID = "0035_reflection_provisional"
REFLECTION_ARCHIVE_INDEX_MIGRATION_ID = "0036_reflection_archive_index"
CARE_PREFERENCE_STATUS_MIGRATION_ID = "0037_care_preference_status"
ENTITY_ALIAS_SOURCE_MIGRATION_ID = "0038_entity_alias_source"
STEP_CHECKPOINT_MIGRATION_ID = "0039_step_checkpoint"
OBSERVATIONS_RETIRE_MIGRATION_ID = "0040_observations_retire"
UTTERANCE_LEDGER_MIGRATION_ID = "0041_utterance_ledger"
COMPANION_LIFE_MIGRATION_ID = "0042_companion_life"
NEEDS_MIGRATION_ID = "0043_needs"
GOAL_REASON_MIGRATION_ID = "0044_goal_reason"
GOAL_TYPES_MIGRATION_ID = "0045_goal_types"
GOAL_PARENT_MIGRATION_ID = "0046_goal_parent"
GOAL_OWNER_MIGRATION_ID = "0047_goal_owner"
GOAL_SUCCESS_CRITERIA_MIGRATION_ID = "0048_goal_success_criteria"
PROJECT_DISAGREEMENTS_MIGRATION_ID = "0049_project_disagreements"
LIFE_DAY_MIGRATION_ID = "0050_life_day"
INNER_THOUGHT_SOURCE_MIGRATION_ID = "0054_inner_thought_source"
DIARY_MIGRATION_ID = "0055_diary"
INITIATIVE_REASON_MIGRATION_ID = "0056_initiative_reason"
MESSAGE_SEQ_MIGRATION_ID = "0059_message_seq"
CURIOSITY_MIGRATION_ID = "0060_curiosity"
DIARY_SOURCE_KIND_MIGRATION_ID = "0061_diary_source_kind"
CURIOSITY_ORIGIN_MIGRATION_ID = "0062_curiosity_origin"
ASSERTION_RETRIEVAL_STATS_MIGRATION_ID = "0063_assertion_retrieval_stats"
INTENTION_FOLLOWED_UP_MIGRATION_ID = "0064_intention_followed_up"
#: 观众识别（G7）：只存计数与显示名，不存任何一条留言内容。
AUDIENCE_IDENTITY_MIGRATION_ID = "0065_audience_identity"
#: 曲库（G4）：歌词时间轴与伴奏引用。伴奏字节在对象仓，这里只存键。
SONGS_MIGRATION_ID = "0066_songs"
#: 消息来源：区分正常对话与水群回合（只影响记忆与提示词，不改会话历史）。
TURN_ORIGIN_MIGRATION_ID = "0067_turn_origin"
#: 记忆作用域映射：断言与记忆对象所属世界。
MEMORY_SCOPE_MAP_MIGRATION_ID = "0068_memory_scope_map"
MEMORY_SCOPE_DIMS_MIGRATION_ID = "0069_memory_scope_dims"
#: 记忆抑制：用户要求「不要再提」的主题。抑制只影响读取，不删除事实。
MEMORY_SUPPRESSIONS_MIGRATION_ID = "0070_memory_suppressions"
#: B站分享学习：用户发来的视频链接与后台学习状态。
SHARE_LEARNING_MIGRATION_ID = "0071_share_learning"
RETIRE_GROUP_CHAT_WORLD_MIGRATION_ID = "0072_retire_group_chat_world"
NATIVE_TABLES_RETIRE_MIGRATION_ID = "0074_native_tables_retire"
KNOWLEDGE_CANDIDATES_MIGRATION_ID = "0073_knowledge_candidates"
#: 退场 native provider 的两张专属表（2026-11-22）。表本身只被已删除的
#: native 实现读写；保留 0068/0069/0070 三条记录在计划里，否则库里带着这三个
#: id 的数据库会变成「不可定位」，按新库拒开。
INITIATIVE_FOUR_ELEMENTS_MIGRATION_ID = "0057_initiative_four_elements"
INITIATIVE_RELATES_TEXT_MIGRATION_ID = "0058_initiative_relates_text"
ASSERTION_REVISION_MIGRATION_ID = "0051_assertion_revision"
CAPABILITY_FINGERPRINT_MIGRATION_ID = "0052_capability_schema_fingerprint"
SKILL_BODY_FINGERPRINT_MIGRATION_ID = "0053_skill_body_fingerprint"
# Ordered ids applied by apply_migrations(). Tests and backup manifests import this
# instead of copying the list; a new migration is added here and in apply_migrations.
MIGRATION_IDS: tuple[str, ...] = (
    INITIAL_MIGRATION_ID,
    ASSETS_MIGRATION_ID,
    SHARED_ACTIVITY_MIGRATION_ID,
    CONVERSATION_MIGRATION_ID,
    COGNITION_MIGRATION_ID,
    ENTITY_ATTENTION_MIGRATION_ID,
    ACTIVITY_MIGRATION_ID,
    EMBEDDING_MIGRATION_ID,
    EMOTION_MIGRATION_ID,
    SELF_REL_MIGRATION_ID,
    GOALS_MIGRATION_ID,
    TEMPORAL_MIGRATION_ID,
    SIM_MIGRATION_ID,
    INNER_MIGRATION_ID,
    CULTURE_MIGRATION_ID,
    WORLD_MIGRATION_ID,
    SKILL_MIGRATION_ID,
    REFLECT_MIGRATION_ID,
    CARE_ID_MIGRATION_ID,
    MEMORY_CONTINUITY_MIGRATION_ID,
    COGNITIVE_COMMIT_MIGRATION_ID,
    EPISODE_SHARED_HISTORY_MIGRATION_ID,
    PROSPECTIVE_INTENT_MIGRATION_ID,
    HOTPATH_INDEX_MIGRATION_ID,
    ASSERTION_SALIENCE_MIGRATION_ID,
    SHARED_PROJECT_LIFECYCLE_MIGRATION_ID,
    PROJECT_SOURCE_PROPAGATION_MIGRATION_ID,
    INITIATIVE_SURFACE_GATE_MIGRATION_ID,
    JOINT_ATTENTION_MIGRATION_ID,
    COMPANION_PROJECT_MIGRATION_ID,
    ACTIVITY_STEP_RUNTIME_MIGRATION_ID,
    STEP_CATCHUP_INDEX_MIGRATION_ID,
    AUTONOMY_CONFIG_MIGRATION_ID,
    REFLECTION_PROVISIONAL_MIGRATION_ID,
    REFLECTION_ARCHIVE_INDEX_MIGRATION_ID,
    CARE_PREFERENCE_STATUS_MIGRATION_ID,
    ENTITY_ALIAS_SOURCE_MIGRATION_ID,
    STEP_CHECKPOINT_MIGRATION_ID,
    OBSERVATIONS_RETIRE_MIGRATION_ID,
    UTTERANCE_LEDGER_MIGRATION_ID,
    COMPANION_LIFE_MIGRATION_ID,
    NEEDS_MIGRATION_ID,
    GOAL_REASON_MIGRATION_ID,
    GOAL_TYPES_MIGRATION_ID,
    GOAL_PARENT_MIGRATION_ID,
    GOAL_OWNER_MIGRATION_ID,
    GOAL_SUCCESS_CRITERIA_MIGRATION_ID,
    PROJECT_DISAGREEMENTS_MIGRATION_ID,
    LIFE_DAY_MIGRATION_ID,
    ASSERTION_REVISION_MIGRATION_ID,
    CAPABILITY_FINGERPRINT_MIGRATION_ID,
    SKILL_BODY_FINGERPRINT_MIGRATION_ID,
    INNER_THOUGHT_SOURCE_MIGRATION_ID,
    DIARY_MIGRATION_ID,
    INITIATIVE_REASON_MIGRATION_ID,
    INITIATIVE_FOUR_ELEMENTS_MIGRATION_ID,
    INITIATIVE_RELATES_TEXT_MIGRATION_ID,
    MESSAGE_SEQ_MIGRATION_ID,
    CURIOSITY_MIGRATION_ID,
    DIARY_SOURCE_KIND_MIGRATION_ID,
    CURIOSITY_ORIGIN_MIGRATION_ID,
    ASSERTION_RETRIEVAL_STATS_MIGRATION_ID,
    INTENTION_FOLLOWED_UP_MIGRATION_ID,
    AUDIENCE_IDENTITY_MIGRATION_ID,
    SONGS_MIGRATION_ID,
    TURN_ORIGIN_MIGRATION_ID,
    MEMORY_SCOPE_MAP_MIGRATION_ID,
    MEMORY_SCOPE_DIMS_MIGRATION_ID,
    MEMORY_SUPPRESSIONS_MIGRATION_ID,
    SHARE_LEARNING_MIGRATION_ID,
    RETIRE_GROUP_CHAT_WORLD_MIGRATION_ID,
    KNOWLEDGE_CANDIDATES_MIGRATION_ID,
    NATIVE_TABLES_RETIRE_MIGRATION_ID,
)

INITIAL_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    id TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    state_revision INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    source TEXT NOT NULL,
    payload TEXT NOT NULL,
    conversation_id TEXT,
    run_id TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    conversation_id TEXT,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    provider_profile TEXT
);
"""

ASSETS_SQL = """
CREATE TABLE IF NOT EXISTS assets (
    asset_id TEXT PRIMARY KEY,
    object_key TEXT NOT NULL,
    storage_profile TEXT NOT NULL,
    media_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    source_kind TEXT,
    source_ref TEXT,
    sensitivity TEXT NOT NULL,
    encryption_state TEXT NOT NULL,
    retention_policy TEXT,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_references (
    asset_id TEXT NOT NULL,
    owner_type TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    purpose TEXT,
    created_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_asset_references_lookup
    ON asset_references (asset_id, owner_type, owner_id);

CREATE TABLE IF NOT EXISTS asset_variants (
    source_asset_id TEXT NOT NULL,
    variant_asset_id TEXT NOT NULL,
    variant_type TEXT NOT NULL,
    generator_version TEXT
);

        CREATE TABLE IF NOT EXISTS object_operations (
            operation_id TEXT PRIMARY KEY,
            object_key TEXT,
            operation_type TEXT NOT NULL,
            state TEXT NOT NULL,
            attempt INTEGER NOT NULL DEFAULT 0,
            last_error TEXT
        );
"""

SHARED_ACTIVITY_SQL = """
CREATE TABLE IF NOT EXISTS shared_activities (
    activity_id TEXT PRIMARY KEY,
    joint_attention_id TEXT NOT NULL,
    participant_roles_json TEXT NOT NULL DEFAULT '{}',
    user_step TEXT,
    companion_step TEXT,
    shared_progress INTEGER NOT NULL DEFAULT 0,
    turn_policy TEXT NOT NULL DEFAULT 'alternating',
    waiting_on TEXT,
    artifact_revision TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_shared_activities_status
    ON shared_activities (status, updated_at);

CREATE TABLE IF NOT EXISTS shared_activity_contributions (
    contribution_id TEXT PRIMARY KEY,
    activity_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    step TEXT NOT NULL,
    artifact_revision TEXT NOT NULL DEFAULT '',
    confirmed_by_other INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_shared_activity_contributions
    ON shared_activity_contributions (activity_id, created_at);
"""


def _sqlite_url(db_path: Path) -> str:
    return f"sqlite+aiosqlite:///{db_path.as_posix()}"


# Connection-level pragmas applied to every pooled connection. WAL is a
# persistent database property, so setting it here is idempotent and removes the
# extra pooled checkout that apply_migrations used to perform on every start.
# synchronous=NORMAL is the documented WAL pairing: a transaction stays durable
# across an application crash; only an OS-level crash can lose the newest
# commits, which is the accepted trade for a single-user local companion.
#
# cache_size is raised off SQLite's 2 MB default. Measured 2026-10-18
# (`scripts/loop_lag.py`, which inserts 20000 rows into `messages` in one
# transaction): with the default cache the insert aborts at **row 19960** with
# `sqlite3.OperationalError: unable to open database file`, and the abort point
# tracks BYTES rather than rows -- a 120-char payload fails at row 17685, not
# 19960. Splitting into 1000-row transactions also avoids it, as does raising the
# cache. The threshold sits between 8 MB and 16 MB:
#
#     cache_size=-2048   -> FAILED at 19960
#     cache_size=-8192   -> FAILED at 19960
#     cache_size=-16384  -> 20000 rows OK
#     cache_size=-32768  -> 20000 rows OK
#
# 16 MB is chosen because it is the smallest value measured to work, not because
# it is round. This is a page cache (memory, per connection), not a file size
# limit: a bounce to disk mid-transaction is what fails, and the message names
# the file rather than the cache, which is why this looked like a path bug for
# three rounds.
_CONNECTION_PRAGMAS: tuple[str, ...] = (
    "PRAGMA foreign_keys=ON",
    "PRAGMA busy_timeout=5000",
    "PRAGMA journal_mode=WAL",
    "PRAGMA synchronous=NORMAL",
    "PRAGMA cache_size=-16384",
)


_DB_KEY_RESOLVER: list[Callable[[], str | None]] = []


def set_db_key_resolver(resolver: Callable[[], str | None] | None) -> None:
    """Register the runtime database-key resolver (11.6 VaultService wiring).

    Called by the VaultService at startup: the resolver derives the SQLCipher
    page key from the vault VMK once the vault is unlocked and returns None
    while sealed (or in plaintext mode). Passing None unregisters — used by
    tests. Environment SORA_DB_KEY still works as the explicit-override path.
    """
    _DB_KEY_RESOLVER.clear()
    if resolver is not None:
        _DB_KEY_RESOLVER.append(resolver)


#: One warning per process when both key sources are set and disagree (U9). The
#: precedence itself is unchanged -- only its silence was the defect.
_ENV_KEY_SHADOWED_WARNED = False

#: Which configured source actually OPENED the live database: "vault" | "env" |
#: None (plaintext, or no engine yet). P-16 (2026-07-20): "the vault wins" was a
#: preference, not a fact about the file -- the key that opens the file wins (see
#: create_engine). This records which one it was, so the surface can say it: a
#: database opened with the ENVIRONMENT key is NOT held by the vault, and saying
#: otherwise would be a claim the file does not support.
_DB_KEY_SOURCE: str | None = None


def db_key_source() -> str | None:
    """Which configured page-key source opened the live database."""
    return _DB_KEY_SOURCE


def _db_key_candidates() -> list[tuple[str, str]]:
    """Every configured page-key source, as (source, key), preferred first.

    "Preferred" is the historical order: the vault resolver first, the
    SORA_DB_KEY override second. WHICH ONE ACTUALLY OPENS THE FILE is a different
    question, and it is decided where the file is known (create_engine) -- a
    preference is not a fact about the file.
    """
    import os

    out: list[tuple[str, str]] = []
    for resolver in _DB_KEY_RESOLVER:
        key = resolver()
        if key:
            out.append(("vault", key))
            break
    env_key = os.environ.get("SORA_DB_KEY") or None
    if env_key:
        out.append(("env", env_key))
    return out


def _db_key() -> str | None:
    """Resolved page key, else the env override, else None (plaintext)."""
    candidates = _db_key_candidates()
    if not candidates:
        return None
    source, key = candidates[0]
    if source == "vault":
        env_key = next((k for s, k in candidates if s == "env"), None)
        _warn_if_env_key_is_shadowed(key, env_key)
    return key


def _warn_if_env_key_is_shadowed(vault_key: str, env_key: str | None) -> None:
    """Say out loud that two key sources are present and the vault one won.

    Measured (probe_key_source_conflict.py): with a resolver key and SORA_DB_KEY
    both set and different, nothing anywhere recorded which one was used. A user
    who converted a database with the documented override and later created a
    vault then has no way to learn that their environment key stopped applying.
    Warning once per process keeps a boot log readable.
    """
    global _ENV_KEY_SHADOWED_WARNED
    if env_key is None or env_key == vault_key or _ENV_KEY_SHADOWED_WARNED:
        return
    _ENV_KEY_SHADOWED_WARNED = True
    logging.getLogger(__name__).warning(
        "SORA_DB_KEY is set but a vault-derived page key takes precedence and the "
        "two differ; the environment key is being ignored. If this database was "
        "encrypted with SORA_DB_KEY, the vault that is open now belongs to a "
        "different key -- clear the vault (or unset SORA_DB_KEY) before starting.",
    )


@dataclass(frozen=True, slots=True)
class _EnginePlan:
    """引导探测的结论：连接参数（None = 明文引擎）与密钥来源读数。"""

    connect_kwargs: dict[str, Any] | None
    key_source: str | None


def _bootstrap_plan(db_path: Path) -> _EnginePlan:
    """密钥与文件形状的全部探测与决策；同步阻塞，只在 to_thread 里跑。

    两个分支里的每一项都是阻塞调用：`header_is_plaintext_sqlite` 读文件首页、
    `verify_page_key` 每个候选做一次约 150ms 的 PBKDF2 页钥验证、`stat` 是
    同步系统调用——多密钥候选时串行数百毫秒，直接跑在事件循环里会把启动期
    的其它协程（IPC 握手、生命泵）全部卡住。异常原样抛出，由 to_thread 传回。
    """

    key = _db_key()
    if key is None:
        # No key at all: the database is plaintext (or not there yet). If the
        # file on disk is encrypted, opening it as plaintext fails inside the
        # codec with "file is not a database" -- an unactionable traceback for
        # a user whose vault is fine but is constructed later in startup
        # (measured 2026-10-18: after a conversion, a keyless boot exits 1 with
        # exactly that message). Name the condition instead.
        from sora.store.sqlcipher_driver import header_is_plaintext_sqlite

        if (
            db_path.exists()
            and db_path.stat().st_size > 0
            and not header_is_plaintext_sqlite(db_path)
        ):
            raise EncryptedDatabaseWithoutKeyError(
                f"{db_path.name} is an encrypted database, but no page key is "
                "available at this point in startup. This is a known ordering "
                "limitation, not a damaged file: the engine is built before the "
                "vault is loaded, so the key cannot exist yet -- for either vault "
                "mode, including a convenience vault that would unlock without a "
                "password. Nothing was modified."
            )
        return _EnginePlan(connect_kwargs=None, key_source=None)

    from sora.store.sqlcipher_driver import (
        build_connect_kwargs,
        driver_available,
        header_is_plaintext_sqlite,
        verify_page_key,
    )

    if not driver_available():
        raise RuntimeError(
            "SORA_DB_KEY is set but the sqlcipher3 driver is not installed"
        )
    if db_path.exists() and header_is_plaintext_sqlite(db_path):
        raise PlaintextDatabaseWithKeyError(
            f"a page key is configured but {db_path.name} is an unencrypted "
            "database. SQLCipher cannot read a plaintext file, and encrypting "
            "an existing database is a conversion that would have to rewrite "
            "every page (including the -wal) -- it is not done automatically, "
            "because an interrupted conversion leaves the database unusable. "
            "Unset SORA_DB_KEY/clear the vault to keep using this data."
        )
    # P-16 decision (2026-07-20): when two sources can supply a key and they
    # differ, the one that actually OPENS this file wins -- and the loser is
    # named. The old rule was "the vault wins", which turned the ordinary
    # sequence (convert with SORA_DB_KEY, later create a vault, restart) into a
    # refusal to start, with the reason two layers away from the cause. A
    # preference is not a fact about the file; the file is.
    candidates = _db_key_candidates()
    winning_source = candidates[0][0] if candidates else None
    if db_path.exists() and db_path.stat().st_size > 0:
        source_name = {"vault": "the open vault", "env": "SORA_DB_KEY"}
        if not verify_page_key(db_path, key):
            for other_source, other_key in candidates[1:]:
                if not verify_page_key(db_path, other_key):
                    continue
                logging.getLogger(__name__).warning(
                    "%s does not open %s, but %s does: using the latter. The "
                    "database is encrypted with the OTHER key, so the vault "
                    "does not protect it -- convert it again (设置 → 隐私与保险库)"
                    " if you want the vault to be the one that holds it.",
                    source_name.get(candidates[0][0], candidates[0][0]),
                    db_path.name,
                    source_name.get(other_source, other_source),
                )
                key = other_key
                winning_source = other_source
                break
            else:
                raise DatabaseKeyRejectedError(
                    f"{db_path.name} is an encrypted database, but none of the "
                    "configured page keys opens it ("
                    + ", ".join(
                        source_name.get(s, s) for s, _ in candidates
                    )
                    + "). Either the key is not the key this file was encrypted "
                    "with, or page 1 of the file is damaged. Nothing was "
                    "modified. Start with the key this database was encrypted "
                    "with, or restore a backup.",
                )
    return _EnginePlan(connect_kwargs=build_connect_kwargs(db_path, key), key_source=winning_source)


async def create_engine(db_path: Path) -> AsyncEngine:
    """Create the single local SQLite engine.

    pool_pre_ping is intentionally not set: the local file database is not a
    network resource, so the extra SELECT 1 before every checkout only adds
    round trips. A genuinely dead connection surfaces as a SQLite error, which
    callers already report as a run failure.

    When SORA_DB_KEY is set, every pooled connection is a SQLCipher connection
    (page-level authenticated encryption, 11.6); the driver consumes the key
    argument before any statement runs. Unset keeps the historical plaintext
    path so existing installs are untouched.

    A key against an *existing plaintext* database is refused up front, with an
    explanation, rather than allowed to fail inside the codec. SQLCipher does
    not treat a plaintext file as "the same database, still unencrypted"; it
    treats it as corrupt, so the driver raises
    ``DatabaseError: file is not a database`` (measured: `hmac check failed for
    pgno=1`). That is an unactionable traceback at startup for a user who did
    the documented thing -- set the override -- on an install that has been
    running without a key. Encryption of an existing database is a CONVERSION
    (decide when, handle the -wal, survive interruption), not a flag flip; until
    that exists, saying so is the honest behavior. A refusal to start is
    recoverable by unsetting the variable, whereas a half-converted database is
    not.
    """
    global _DB_KEY_SOURCE
    # 先清空再选路：中途抛错（明文库带键、密钥被拒、驱动缺失）时不能把
    # 上一次 create_engine 的来源残留在读数里。
    _DB_KEY_SOURCE = None
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # 探测与决策全部阻塞（PBKDF2/文件读/stat）：放线程池，事件循环不被
    # 启动引导卡住。异常（PlaintextDatabaseWithKeyError 等）由 to_thread
    # 原样传回。
    plan = await asyncio.to_thread(_bootstrap_plan, db_path)
    _DB_KEY_SOURCE = plan.key_source
    if plan.connect_kwargs is not None:
        import aiosqlite

        kwargs = plan.connect_kwargs

        def _aiosqlite_encrypted_creator(*_a: object, **_k: object) -> object:
            # The dialect forwards its default kwargs; we discard them and open
            # through aiosqlite ourselves with the sqlcipher3 factory + URI key
            # (key consumed by the codec before any statement runs).
            return aiosqlite.connect(**kwargs)

        engine = create_async_engine(
            _sqlite_url(db_path),
            connect_args={"async_creator_fn": _aiosqlite_encrypted_creator},
        )
    else:
        engine = create_async_engine(_sqlite_url(db_path))

    @event.listens_for(engine.sync_engine, "connect")
    def _on_connect(dbapi_connection, _record) -> None:  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        for pragma in _CONNECTION_PRAGMAS:
            cursor.execute(pragma)
        cursor.close()

    return engine


# Ordered (id, runner) pairs. Static SQL migrations carry their script; the
# remaining entries are the numbered DDL functions defined below. Adding a
# migration means adding one id constant, one entry here, and one function.
_STATIC_MIGRATIONS: tuple[tuple[str, str], ...] = (
    (INITIAL_MIGRATION_ID, INITIAL_SQL),
    (ASSETS_MIGRATION_ID, ASSETS_SQL),
    (SHARED_ACTIVITY_MIGRATION_ID, SHARED_ACTIVITY_SQL),
)


def _numbered_migrations() -> tuple[tuple[str, Any], ...]:
    """Late-bound so the DDL functions below can be defined after this module's head."""
    return (
        (CONVERSATION_MIGRATION_ID, _apply_0004_conversation),
        (COGNITION_MIGRATION_ID, _apply_0005_cognition),
        (ENTITY_ATTENTION_MIGRATION_ID, _apply_0006_entity_attention),
        (ACTIVITY_MIGRATION_ID, _apply_0007_activity),
        (EMBEDDING_MIGRATION_ID, _apply_0008_embedding),
        (EMOTION_MIGRATION_ID, _apply_0009_emotion),
        (SELF_REL_MIGRATION_ID, _apply_0010_self_rel),
        (GOALS_MIGRATION_ID, _apply_0011_goals),
        (TEMPORAL_MIGRATION_ID, _apply_0012_temporal),
        (SIM_MIGRATION_ID, _apply_0013_sim),
        (INNER_MIGRATION_ID, _apply_0014_inner),
        (CULTURE_MIGRATION_ID, _apply_0015_culture),
        (WORLD_MIGRATION_ID, _apply_0016_world),
        (SKILL_MIGRATION_ID, _apply_0017_skill),
        (REFLECT_MIGRATION_ID, _apply_0018_reflect),
        (CARE_ID_MIGRATION_ID, _apply_0019_care_id),
        (MEMORY_CONTINUITY_MIGRATION_ID, _apply_0020_memory_continuity),
        (COGNITIVE_COMMIT_MIGRATION_ID, _apply_0021_cognitive_commit),
        (EPISODE_SHARED_HISTORY_MIGRATION_ID, _apply_0022_episode_shared_history),
        (PROSPECTIVE_INTENT_MIGRATION_ID, _apply_0023_prospective_intent),
        (HOTPATH_INDEX_MIGRATION_ID, _apply_0024_hotpath_indexes),
        (ASSERTION_SALIENCE_MIGRATION_ID, _apply_0025_assertion_salience),
        (SHARED_PROJECT_LIFECYCLE_MIGRATION_ID, _apply_0026_shared_project_lifecycle),
        (PROJECT_SOURCE_PROPAGATION_MIGRATION_ID, _apply_0027_project_source_propagation),
        (INITIATIVE_SURFACE_GATE_MIGRATION_ID, _apply_0028_initiative_surface_gate),
        (JOINT_ATTENTION_MIGRATION_ID, _apply_0029_joint_attention_copresence),
        (COMPANION_PROJECT_MIGRATION_ID, _apply_0031_companion_project_owner),
        (ACTIVITY_STEP_RUNTIME_MIGRATION_ID, _apply_0032_activity_step_runtime),
        (STEP_CATCHUP_INDEX_MIGRATION_ID, _apply_0033_step_catchup_index),
        (AUTONOMY_CONFIG_MIGRATION_ID, _apply_0034_autonomy_config_ledger),
        (REFLECTION_PROVISIONAL_MIGRATION_ID, _apply_0035_reflection_provisional),
        (REFLECTION_ARCHIVE_INDEX_MIGRATION_ID, _apply_0036_reflection_archive_index),
        (CARE_PREFERENCE_STATUS_MIGRATION_ID, _apply_0037_care_preference_status),
        (ENTITY_ALIAS_SOURCE_MIGRATION_ID, _apply_0038_entity_alias_source),
        (STEP_CHECKPOINT_MIGRATION_ID, _apply_0039_step_checkpoint),
        (OBSERVATIONS_RETIRE_MIGRATION_ID, _apply_0040_observations_retire),
        (UTTERANCE_LEDGER_MIGRATION_ID, _apply_0041_utterance_ledger),
        (COMPANION_LIFE_MIGRATION_ID, _apply_0042_companion_life),
        (NEEDS_MIGRATION_ID, _apply_0043_needs),
        (GOAL_REASON_MIGRATION_ID, _apply_0044_goal_reason),
        (GOAL_TYPES_MIGRATION_ID, _apply_0045_goal_types),
        (GOAL_PARENT_MIGRATION_ID, _apply_0046_goal_parent),
        (GOAL_OWNER_MIGRATION_ID, _apply_0047_goal_owner),
        (GOAL_SUCCESS_CRITERIA_MIGRATION_ID, _apply_0048_goal_success_criteria),
        (PROJECT_DISAGREEMENTS_MIGRATION_ID, _apply_0049_project_disagreements),
        (LIFE_DAY_MIGRATION_ID, _apply_0050_life_day),
        (ASSERTION_REVISION_MIGRATION_ID, _apply_0051_assertion_revision),
        (CAPABILITY_FINGERPRINT_MIGRATION_ID, _apply_0052_capability_schema_fingerprint),
        (SKILL_BODY_FINGERPRINT_MIGRATION_ID, _apply_0053_skill_body_fingerprint),
        (INNER_THOUGHT_SOURCE_MIGRATION_ID, _apply_0054_inner_thought_source),
        (DIARY_MIGRATION_ID, _apply_0055_diary),
        (INITIATIVE_REASON_MIGRATION_ID, _apply_0056_initiative_reason),
        (
            INITIATIVE_FOUR_ELEMENTS_MIGRATION_ID,
            _apply_0057_initiative_four_elements,
        ),
        (
            INITIATIVE_RELATES_TEXT_MIGRATION_ID,
            _apply_0058_initiative_relates_text,
        ),
        (MESSAGE_SEQ_MIGRATION_ID, _apply_0059_message_seq),
        (CURIOSITY_MIGRATION_ID, _apply_0060_curiosity),
        (DIARY_SOURCE_KIND_MIGRATION_ID, _apply_0061_diary_source_kind),
        (CURIOSITY_ORIGIN_MIGRATION_ID, _apply_0062_curiosity_origin),
        (ASSERTION_RETRIEVAL_STATS_MIGRATION_ID, _apply_0063_assertion_retrieval_stats),
        (INTENTION_FOLLOWED_UP_MIGRATION_ID, _apply_0064_intention_followed_up),
        (AUDIENCE_IDENTITY_MIGRATION_ID, _apply_0065_audience_identity),
        (SONGS_MIGRATION_ID, _apply_0066_songs),
        (TURN_ORIGIN_MIGRATION_ID, _apply_0067_turn_origin),
        (MEMORY_SCOPE_MAP_MIGRATION_ID, _apply_0068_memory_scope_map),
        (MEMORY_SCOPE_DIMS_MIGRATION_ID, _apply_0069_memory_scope_dims),
        (MEMORY_SUPPRESSIONS_MIGRATION_ID, _apply_0070_memory_suppressions),
        (SHARE_LEARNING_MIGRATION_ID, _apply_0071_share_learning),
        (
            RETIRE_GROUP_CHAT_WORLD_MIGRATION_ID,
            _apply_0072_retire_group_chat_world,
        ),
        (
            KNOWLEDGE_CANDIDATES_MIGRATION_ID,
            _apply_0073_knowledge_candidates,
        ),
        (NATIVE_TABLES_RETIRE_MIGRATION_ID, _apply_0074_native_tables_retire),
    )


async def _apply_0040_observations_retire(conn) -> None:  # type: ignore[no-untyped-def]
    """Retire the never-read observations table (E11, 2026-10-10).

    0006 created it as the write side of a perception capability that never
    got a product surface: zero production writes, zero reads, and therefore
    no source ledger — the exact unaccounted-write shape the entity slice
    flagged in its [S4]. Dropping it is the only way the propagation
    exemption disappears instead of being re-explained forever. A future
    perception slice must recreate the table WITH a source column and a
    _KIND_TABLES registration first (decision doc [S4].1).
    """

    await conn.execute(text("DROP TABLE IF EXISTS observations"))


async def _apply_0041_utterance_ledger(conn) -> None:  # type: ignore[no-untyped-def]
    """Utterance ledger: every way she speaks becomes a record (plan §3).

    The message row stays the single source of truth for "she said"; the new
    columns carry modality (text/voice/call/image), media asset references
    (bytes live in the object store, the ledger keeps only refs) and which
    model face produced the utterance. Existing rows default to text --
    every pre-migration message was a text message, so no backfill lies.
    """

    await _ensure_column(conn, "messages", "modality", "TEXT NOT NULL DEFAULT 'text'")
    await _ensure_column(conn, "messages", "media_assets", "TEXT")
    await _ensure_column(conn, "messages", "produced_by", "TEXT")


async def _apply_0042_companion_life(conn) -> None:  # type: ignore[no-untyped-def]
    """Her own life: schedule/availability + evolving interests (companion-life-slice §1)."""
    await ensure_companion_life_tables(conn)


async def ensure_companion_life_tables(conn) -> None:  # type: ignore[no-untyped-def]
    """Idempotent companion_life DDL + seed row; the one place it is declared.

    Run by migration 0042 AND by CompanionLifeStore.ensure_schema, like
    ensure_needs_tables. (0042 was first written as two inlined copies plus a
    registry nobody read; the seed timestamp had already drifted between them.)
    """
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS companion_life_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                workday_start TEXT NOT NULL DEFAULT '09:00',
                workday_end TEXT NOT NULL DEFAULT '18:00',
                override_kind TEXT,
                override_note TEXT,
                override_until TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS companion_interests (
                id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                kind TEXT NOT NULL,
                note TEXT,
                strength INTEGER NOT NULL DEFAULT 0,
                last_touched_at TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            INSERT INTO companion_life_state (id, workday_start, workday_end, updated_at)
            VALUES (1, '09:00', '18:00', :ts)
            ON CONFLICT(id) DO NOTHING
            """
        ),
        {"ts": _utc_now()},
    )


async def ensure_needs_tables(conn) -> None:  # type: ignore[no-untyped-def]
    """Idempotent companion_needs DDL; the one place the table is declared.

    Run by migration 0043 AND by NeedsStore.ensure_schema (in-process test
    databases) -- same single-source discipline as 0042, expressed as a
    callable so both tracks share not just the text but the execution.
    """
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS companion_needs (
                need_id TEXT PRIMARY KEY,
                level REAL NOT NULL,
                trend REAL NOT NULL DEFAULT 0,
                contributors TEXT NOT NULL DEFAULT '[]',
                last_updated TEXT NOT NULL
            )
            """
        )
    )
    now = _utc_now()
    for need_id in (
        "coherence",
        "connection",
        "autonomy",
        "competence",
        "curiosity",
        "rest",
        "expression",
        "order",
    ):
        await conn.execute(
            text(
                """
                INSERT INTO companion_needs
                    (need_id, level, trend, contributors, last_updated)
                VALUES (:need, 0.5, 0.0, '[]', :ts)
                ON CONFLICT(need_id) DO NOTHING
                """
            ),
            {"need": need_id, "ts": now},
        )


async def _apply_0043_needs(conn) -> None:  # type: ignore[no-untyped-def]
    """Needs signals (goals-life §2): eight seeded rows at neutral 0.5."""
    await ensure_needs_tables(conn)


def _refuse_if_db_is_newer(recorded: set[str]) -> None:
    """Raise when the database carries migrations this build cannot place.

    Two ways a recorded id can be "ahead" of this build, both refused:

    - it IS in the plan but past the point this build knows (a genuinely newer
      release recorded it);
    - it is NOT in the plan at all -- a naming scheme this build has never
      seen. Un-placeable is treated as newer, because the alternative is
      guessing "it is probably old", which is the exact failure this guard
      exists to prevent.

    Position in ``MIGRATION_IDS`` is the comparison, never the id strings:
    ``0010_self_relationship`` vs ``0009_appraisal_emotion`` compare the
    wrong way as text only by luck of zero padding, and any future
    non-prefixed or renumbered id would break it outright.
    """
    order = {migration_id: position for position, migration_id in enumerate(MIGRATION_IDS)}
    known_last = len(MIGRATION_IDS) - 1
    db_last = max((order[mid] for mid in recorded if mid in order), default=-1)
    unplaceable = sorted(mid for mid in recorded if mid not in order)
    if db_last > known_last or unplaceable:
        # An unplaceable id is the most informative answer when one exists: it
        # names something this build genuinely cannot place, whereas the last
        # positioned id is merely "the newest one I happen to recognise". The
        # latter is still reported (as binary_generation) and the full list of
        # unrecognised ids is on `unknown`, so nothing is lost either way.
        db_generation = unplaceable[-1] if unplaceable else MIGRATION_IDS[db_last]
        raise SchemaTooNewError(
            db_generation=db_generation,
            binary_generation=MIGRATION_IDS[known_last],
            unknown=sorted(
                [MIGRATION_IDS[i] for i in range(known_last + 1, db_last + 1)] + unplaceable
            ),
        )


async def apply_migrations(engine: AsyncEngine) -> list[str]:
    """Apply every not-yet-recorded migration once, in MIGRATION_IDS order.

    The runner consults schema_migrations a single time and then walks the
    ordered plan, so the number of SQL round trips is proportional to the
    migrations actually pending rather than to the size of the plan. Each
    migration still commits its own id, and the whole run shares one
    transaction, so an interrupted run leaves the database on a migration
    boundary exactly as before.

    Refuses to touch a database from a LATER generation (11.10's 旧二进制拒写
    新库). The one-way check that used to exist -- "ids I know that the db
    lacks" -- is exactly backwards for this: an old binary sees nothing
    missing and writes into columns it has never heard of. Generation is
    compared by POSITION in MIGRATION_IDS, never by comparing the id strings,
    because the ids are name-prefixed and their lexicographic order is not
    their sequence order.
    """
    applied: list[str] = []
    async with engine.begin() as conn:
        # The SQLite driver does not start a transaction for DDL implicitly.
        await conn.execute(text("BEGIN IMMEDIATE"))
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    id TEXT PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )
        )
        existing = {
            row[0] for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
        }

        # Refuse a NEWER database before applying anything. Raised inside this
        # transaction, so a refused open writes nothing at all -- not even a
        # migration this build could have run.
        _refuse_if_db_is_newer(existing)

        async def _record(migration_id: str) -> None:
            await conn.execute(
                text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                {"id": migration_id, "ts": _utc_now()},
            )
            applied.append(migration_id)

        for migration_id, sql in _STATIC_MIGRATIONS:
            if migration_id in existing:
                continue
            for stmt in _split_statements(sql):
                await conn.execute(text(stmt))
            await _record(migration_id)

        for migration_id, runner in _numbered_migrations():
            if migration_id in existing:
                continue
            await runner(conn)
            await _record(migration_id)

    # Hot-path indexes are pure derived state: creating them changes no row and
    # no result, and every statement is CREATE INDEX IF NOT EXISTS. They are
    # therefore reconciled on every start rather than only when their migration
    # id is new. Without this, an installation that already recorded the
    # migration id would never receive an index added to the list later, and a
    # dropped or corrupted index would stay missing forever.
    #
    # The existence check is one query. Issuing all 23 CREATE INDEX IF NOT EXISTS
    # statements unconditionally costs 23 statements on every start; with the
    # check it costs one, plus only the statements that are actually needed.
    async with engine.begin() as conn:
        await conn.execute(text("BEGIN IMMEDIATE"))
        present = {
            row[0]
            for row in (
                await conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'index'")
                )
            ).all()
        }
        for name, statement in _HOTPATH_INDEXES:
            if name not in present and await _hotpath_index_is_available(conn, name):
                await conn.execute(text(statement))

    return applied


async def _ensure_column(conn, table: str, col: str, decl: str) -> None:  # type: ignore[no-untyped-def]
    rows = (await conn.execute(text(f"PRAGMA table_info({table})"))).all()
    names = {r[1] for r in rows}
    if col not in names:
        await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {decl}"))


async def _apply_0004_conversation(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                state_revision INTEGER NOT NULL DEFAULT 0
            )
            """
        )
    )
    await _ensure_column(conn, "messages", "run_id", "TEXT")
    await _ensure_column(conn, "messages", "seq", "INTEGER NOT NULL DEFAULT 0")
    await _ensure_column(conn, "messages", "status", "TEXT NOT NULL DEFAULT 'complete'")
    await _ensure_column(conn, "runs", "error", "TEXT")
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS tool_operations (
                operation_id TEXT PRIMARY KEY,
                run_id TEXT,
                name TEXT NOT NULL,
                args_hash TEXT NOT NULL,
                state TEXT NOT NULL,
                idempotency_key TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_error TEXT
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_tool_ops_idem
            ON tool_operations (idempotency_key)
            WHERE idempotency_key IS NOT NULL
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS interaction_evidence (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                run_id TEXT,
                kind TEXT NOT NULL,
                source TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0005_cognition(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS evidence_events (
                id TEXT PRIMARY KEY,
                conversation_id TEXT,
                run_id TEXT,
                kind TEXT NOT NULL,
                source TEXT NOT NULL,
                content TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS episodes (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                conversation_id TEXT,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                status TEXT NOT NULL DEFAULT 'active'
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS episode_evidence (
                episode_id TEXT NOT NULL,
                evidence_id TEXT NOT NULL,
                PRIMARY KEY (episode_id, evidence_id)
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS assertions (
                id TEXT PRIMARY KEY,
                subject TEXT NOT NULL,
                predicate TEXT NOT NULL,
                object TEXT NOT NULL,
                confidence REAL NOT NULL DEFAULT 1.0,
                status TEXT NOT NULL DEFAULT 'active',
                source_evidence_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                superseded_by TEXT
            )
            """
        )
    )
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS idx_assertions_active "
            "ON assertions (subject, predicate, status)"
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS assertion_fts (
                assertion_id TEXT PRIMARY KEY,
                subject TEXT NOT NULL,
                predicate TEXT NOT NULL,
                object TEXT NOT NULL,
                status TEXT NOT NULL,
                tokenize TEXT NOT NULL
            )
            """
        )
    )
    # FTS5 virtual table for Chinese-friendly search (content synced from assertions).
    await conn.execute(
        text(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS assertion_search USING fts5(
                assertion_id UNINDEXED,
                subject,
                predicate,
                object,
                tokenize='unicode61'
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS memory_tombstones (
                target_type TEXT NOT NULL,
                target_id TEXT PRIMARY KEY,
                reason TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS working_memory (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                conversation_id TEXT,
                retrieved_json TEXT NOT NULL DEFAULT '[]',
                recent_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0006_entity_attention(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS entities (
                entity_id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL,
                canonical_label TEXT NOT NULL,
                lifecycle_status TEXT NOT NULL DEFAULT 'active',
                merged_into TEXT,
                created_at TEXT NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS entity_aliases (
                alias TEXT PRIMARY KEY,
                entity_id TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS observations (
                observation_id TEXT PRIMARY KEY,
                source_kind TEXT NOT NULL,
                source_ref TEXT,
                content TEXT NOT NULL,
                reliability REAL NOT NULL,
                captured_at TEXT NOT NULL,
                valid_until TEXT
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS attention_focus (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                focus_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS confidence_claims (
                claim_id TEXT PRIMARY KEY,
                claim_type TEXT NOT NULL,
                target_ref TEXT NOT NULL,
                probability_band TEXT NOT NULL,
                evidence_quality TEXT NOT NULL,
                decided_action TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0007_activity(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS shared_projects (
                project_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'story',
                status TEXT NOT NULL DEFAULT 'active',
                current_version INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS project_artifacts (
                artifact_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                content TEXT NOT NULL,
                author TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS project_contributions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                author TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS project_questions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                question TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS relationship_agreements (
                agreement_id TEXT PRIMARY KEY,
                text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                source TEXT NOT NULL DEFAULT 'user',
                created_at TEXT NOT NULL,
                superseded_by TEXT
            )
            """
        )
    )


async def _apply_0008_embedding(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS embedding_spaces (
                space_id TEXT PRIMARY KEY,
                model_id TEXT NOT NULL,
                dim INTEGER NOT NULL,
                distance TEXT NOT NULL DEFAULT 'cosine',
                generation INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS embedding_cache (
                cache_id TEXT PRIMARY KEY,
                space_id TEXT NOT NULL,
                generation INTEGER NOT NULL,
                target_type TEXT NOT NULL,
                target_id TEXT NOT NULL,
                vector BLOB,
                source_revision INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_emb_cache_target "
            "ON embedding_cache (space_id, generation, target_type, target_id)"
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS index_outbox (
                outbox_id TEXT PRIMARY KEY,
                space_id TEXT NOT NULL,
                generation INTEGER NOT NULL,
                op TEXT NOT NULL,
                target_type TEXT NOT NULL,
                target_id TEXT NOT NULL,
                payload TEXT,
                state TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS index_progress (
                space_id TEXT PRIMARY KEY,
                generation INTEGER NOT NULL,
                confirmed_cursor TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0009_emotion(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS appraisals (
                appraisal_id TEXT PRIMARY KEY,
                event_ref TEXT NOT NULL,
                perspective TEXT NOT NULL,
                novelty REAL NOT NULL DEFAULT 0.5,
                pleasantness REAL NOT NULL DEFAULT 0.0,
                goal_congruence REAL NOT NULL DEFAULT 0.0,
                agency TEXT NOT NULL DEFAULT 'unknown',
                controllability REAL NOT NULL DEFAULT 0.5,
                certainty REAL NOT NULL DEFAULT 0.5,
                trust_implication REAL NOT NULL DEFAULT 0.0,
                meaning TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0.5,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS emotion_episodes (
                emotion_id TEXT PRIMARY KEY,
                labels_json TEXT NOT NULL,
                valence REAL NOT NULL,
                arousal REAL NOT NULL,
                dominance REAL NOT NULL DEFAULT 0.5,
                trigger_appraisal_id TEXT,
                started_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS mood_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                valence REAL NOT NULL DEFAULT 0.0,
                arousal REAL NOT NULL DEFAULT 0.3,
                updated_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0010_self_rel(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS self_identity (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                core_stance TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS self_narrative_events (
                id TEXT PRIMARY KEY,
                summary TEXT NOT NULL,
                appraisal_id TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS relationship_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                trust REAL NOT NULL DEFAULT 0.5,
                familiarity REAL NOT NULL DEFAULT 0.1,
                boundary_json TEXT NOT NULL DEFAULT '{}',
                last_repair_at TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS relationship_events (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                trust_delta REAL NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0011_goals(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS goals (
                goal_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'project',
                status TEXT NOT NULL DEFAULT 'active',
                priority REAL NOT NULL DEFAULT 0.5,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS goal_steps (
                step_id TEXT PRIMARY KEY,
                goal_id TEXT NOT NULL,
                text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS life_activities (
                activity_id TEXT PRIMARY KEY,
                goal_id TEXT,
                title TEXT NOT NULL,
                energy_cost REAL NOT NULL DEFAULT 0.2,
                status TEXT NOT NULL DEFAULT 'idle',
                last_run_at TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS initiative_candidates (
                candidate_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                reason TEXT NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}',
                state TEXT NOT NULL DEFAULT 'proposed',
                expires_at TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0012_temporal(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS temporal_landmarks (
                landmark_id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                kind TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'user'
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS rituals (
                ritual_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                schedule_hint TEXT NOT NULL DEFAULT 'daily',
                status TEXT NOT NULL DEFAULT 'active',
                last_fired_at TEXT,
                requires_confirmation INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS ritual_occurrences (
                occurrence_id TEXT PRIMARY KEY,
                ritual_id TEXT NOT NULL,
                scheduled_for TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'pending',
                note TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS experienced_intervals (
                interval_id TEXT PRIMARY KEY,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                reason TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0013_sim(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS simulations (
                simulation_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                prompt TEXT NOT NULL,
                world TEXT NOT NULL DEFAULT 'simulation',
                status TEXT NOT NULL DEFAULT 'done',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS simulation_branches (
                branch_id TEXT PRIMARY KEY,
                simulation_id TEXT NOT NULL,
                label TEXT NOT NULL,
                outcome_note TEXT NOT NULL,
                risk TEXT NOT NULL DEFAULT 'medium',
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0014_inner(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS inner_thoughts (
                thought_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                content TEXT NOT NULL,
                visibility TEXT NOT NULL DEFAULT 'private',
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS share_decisions (
                decision_id TEXT PRIMARY KEY,
                thought_id TEXT NOT NULL,
                decided TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0015_culture(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS culture_items (
                item_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                times_used INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS play_sessions (
                session_id TEXT PRIMARY KEY,
                game_kind TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'open',
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS play_branches (
                branch_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                branch_label TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0016_world(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS interests (
                interest_id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS world_claims (
                claim_id TEXT PRIMARY KEY,
                claim TEXT NOT NULL,
                source_ref TEXT NOT NULL DEFAULT '',
                source_kind TEXT NOT NULL DEFAULT 'system',
                confidence REAL NOT NULL DEFAULT 0.5,
                status TEXT NOT NULL DEFAULT 'active',
                valid_until TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS viewpoints (
                viewpoint_id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                position TEXT NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.4,
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0017_skill(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS capabilities (
                capability_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                version TEXT NOT NULL DEFAULT '1',
                status TEXT NOT NULL DEFAULT 'disabled',
                risk TEXT NOT NULL DEFAULT 'low',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS skill_trials (
                trial_id TEXT PRIMARY KEY,
                capability_id TEXT NOT NULL,
                outcome TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS competence_profiles (
                capability_id TEXT PRIMARY KEY,
                confidence REAL NOT NULL DEFAULT 0.0,
                last_calibrated_at TEXT
            )
            """
        )
    )


async def _apply_0018_reflect(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS reflections (
                reflection_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                text TEXT NOT NULL,
                evidence_json TEXT NOT NULL DEFAULT '[]',
                confidence REAL NOT NULL DEFAULT 0.5,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS retention_policies (
                name TEXT PRIMARY KEY,
                max_rows INTEGER NOT NULL,
                keep_days INTEGER NOT NULL DEFAULT 365,
                enabled INTEGER NOT NULL DEFAULT 1
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS retention_actions (
                action_id TEXT PRIMARY KEY,
                policy TEXT NOT NULL,
                target_kind TEXT NOT NULL,
                action TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0019_care_id(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS care_preferences (
                pref_id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                preference TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'user',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS care_resources (
                resource_id TEXT PRIMARY KEY,
                region TEXT NOT NULL,
                kind TEXT NOT NULL,
                name TEXT NOT NULL,
                contact TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT ''
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS identity_versions (
                version_id TEXT PRIMARY KEY,
                stance TEXT NOT NULL,
                version INTEGER NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS identity_drifts (
                drift_id TEXT PRIMARY KEY,
                from_version INTEGER NOT NULL,
                to_version INTEGER NOT NULL,
                signal TEXT NOT NULL,
                severity REAL NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
    )


#: 0020 的四条 memory_revision 触发器：表名与主键列。脚本由
#: _memory_revision_trigger_script() 统一拼成，交给 _split_statements 切分执行。
_MEMORY_REVISION_TRIGGER_TARGETS = (
    ("messages", "id"),
    ("interaction_evidence", "id"),
    ("care_preferences", "pref_id"),
    ("relationship_agreements", "agreement_id"),
)


def _memory_revision_trigger_script() -> str:
    """返回 0020 的四条 CREATE TRIGGER 脚本，供 _split_statements 切分。

    每条 BEGIN...END 体内都有分号；状态机按触发器体边界切分，裸
    str.split(";") 会把体切开。四条拼在同一个脚本里，与 0020 其余
    DDL 共用一条执行路径。
    """
    return ";\n".join(
        f"""
            CREATE TRIGGER {table}_memory_revision AFTER INSERT ON {table}
            BEGIN
                UPDATE {table} SET memory_revision =
                    (SELECT revision FROM memory_context_state WHERE id = 1)
                WHERE {key} = NEW.{key};
            END
        """
        for table, key in _MEMORY_REVISION_TRIGGER_TARGETS
    ) + ";"


async def _apply_0020_memory_continuity(conn) -> None:  # type: ignore[no-untyped-def]
    await _ensure_column(conn, "evidence_events", "message_id", "TEXT")
    await _ensure_column(conn, "messages", "memory_revision", "INTEGER NOT NULL DEFAULT 0")
    await _ensure_column(
        conn, "interaction_evidence", "memory_revision", "INTEGER NOT NULL DEFAULT 0"
    )
    await _ensure_column(conn, "care_preferences", "memory_revision", "INTEGER NOT NULL DEFAULT 0")
    await _ensure_column(
        conn, "relationship_agreements", "memory_revision", "INTEGER NOT NULL DEFAULT 0"
    )
    for statement in _split_statements("""
        CREATE TABLE assertion_sources (
            assertion_id TEXT NOT NULL REFERENCES assertions(id),
            evidence_id TEXT NOT NULL REFERENCES evidence_events(id),
            relation TEXT NOT NULL DEFAULT 'supports',
            created_at TEXT NOT NULL,
            PRIMARY KEY (assertion_id, evidence_id)
        );
        CREATE INDEX idx_assertion_sources_evidence ON assertion_sources (evidence_id);
        INSERT INTO assertion_sources (assertion_id, evidence_id, created_at)
            SELECT a.id, a.source_evidence_id, a.created_at FROM assertions a
            JOIN evidence_events e ON e.id = a.source_evidence_id;
        CREATE TABLE memory_retrieval_traces (
            id TEXT PRIMARY KEY,
            query TEXT NOT NULL,
            purpose TEXT NOT NULL,
            candidates_json TEXT NOT NULL,
            selected_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE memory_context_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            revision INTEGER NOT NULL DEFAULT 0,
            reset_at TEXT
        );
        INSERT INTO memory_context_state (id, revision) VALUES (1, 0);
    """):
        await conn.execute(text(statement))
    # Revision fences survive clock changes and SQLite rowid reuse/VACUUM.
    # 四条 CREATE TRIGGER 与上面的 DDL 走同一条路径：BEGIN...END 体内的
    # 分号由 _split_statements 按触发器体边界判定。
    for statement in _split_statements(_memory_revision_trigger_script()):
        await conn.execute(text(statement))
    from sora.cognition.lifecycle import (
        clear_forgotten_nickname,
        invalidate_assertions,
        invalidate_projections,
    )

    legacy_deleted = set(
        (
            await conn.execute(
                text("""
        SELECT id FROM assertions WHERE status = 'deleted'
            OR id IN (SELECT target_id FROM memory_tombstones WHERE target_type = 'assertion')
            OR source_evidence_id IN
                (SELECT target_id FROM memory_tombstones WHERE target_type = 'evidence')
    """)
            )
        ).scalars()
    )
    await invalidate_assertions(conn, legacy_deleted, "legacy_forget", _utc_now())
    forgotten = set(
        (
            await conn.execute(
                text("""
        SELECT target_id FROM memory_tombstones WHERE target_type IN ('assertion', 'evidence')
    """)
            )
        )
        .scalars()
        .all()
    )
    if forgotten:
        await invalidate_projections(conn, forgotten, "legacy_forget", _utc_now())
        await clear_forgotten_nickname(conn)
    for statement in _split_statements("""
        UPDATE memory_context_state SET revision = 1,
            reset_at = (SELECT MAX(created_at) FROM memory_tombstones)
            WHERE EXISTS (SELECT 1 FROM memory_tombstones);
        DELETE FROM working_memory WHERE EXISTS (SELECT 1 FROM memory_tombstones);
        DELETE FROM attention_focus WHERE EXISTS (SELECT 1 FROM memory_tombstones);
        DELETE FROM confidence_claims WHERE EXISTS (SELECT 1 FROM memory_tombstones);
    """):
        await conn.execute(text(statement))


async def _apply_0021_cognitive_commit(conn) -> None:  # type: ignore[no-untyped-def]
    """Unified cognitive commit ledger: commit counter + explanation traces (11.2)."""
    for statement in _split_statements("""
        CREATE TABLE IF NOT EXISTS cognitive_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            revision INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS commit_traces (
            id TEXT PRIMARY KEY,
            revision INTEGER NOT NULL,
            owner TEXT NOT NULL,
            evidence_json TEXT NOT NULL DEFAULT '[]',
            change_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_commit_traces_revision
            ON commit_traces(revision);
    """):
        await conn.execute(text(statement))
    await conn.execute(
        text(
            """
            INSERT INTO cognitive_state (id, revision, updated_at)
            VALUES (1, 0, :ts)
            ON CONFLICT(id) DO NOTHING
            """
        ),
        {"ts": _utc_now()},
    )


async def _apply_0022_episode_shared_history(conn) -> None:  # type: ignore[no-untyped-def]
    """Episode lifecycle fields and multi-perspective appraisal links (11.3)."""
    for table, col, decl in (
        ("episodes", "participants_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("episodes", "activity_id", "TEXT"),
        ("episodes", "subjective_summary", "TEXT NOT NULL DEFAULT ''"),
        ("episodes", "closure_state", "TEXT NOT NULL DEFAULT 'open'"),
        ("appraisals", "episode_id", "TEXT"),
        ("appraisals", "supersedes_id", "TEXT"),
        ("appraisals", "status", "TEXT NOT NULL DEFAULT 'active'"),
        ("appraisals", "revision", "INTEGER NOT NULL DEFAULT 1"),
    ):
        await _ensure_column(conn, table, col, decl)


async def _apply_0023_prospective_intent(conn) -> None:  # type: ignore[no-untyped-def]
    """Future cues that may be proposed once, then closed by expiry, completion, or forget."""
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS prospective_intentions (
                intention_id TEXT PRIMARY KEY,
                cue TEXT NOT NULL,
                action TEXT NOT NULL,
                due_at TEXT,
                status TEXT NOT NULL DEFAULT 'open',
                source_evidence_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
    )


# Indexes for the query shapes the runtime actually issues. Every entry is
# CREATE INDEX IF NOT EXISTS, so re-running the migration on an existing
# database only pays a schema lookup when the index is already present.
#
# * evidence_events: _ANSWERABLE scans evidence by id; the tombstone/replay
#   checks look up evidence rowid order; episode summaries join by run.
# * appraisals: episode and tool appraisal lookups filter on event_ref.
# * tool_operations: run recovery and recent tool evidence filter on run_id.
# * messages/runs: history reads and restart recovery filter on conversation.
# * index_outbox: drain and null-cache sweeps filter space + state, and the
#   rebuild verifies pending deletes by generation.
_HOTPATH_INDEXES: tuple[tuple[str, str], ...] = (
    (
        "idx_evidence_conversation",
        "CREATE INDEX IF NOT EXISTS idx_evidence_conversation "
        "ON evidence_events (conversation_id, recorded_at)",
    ),
    (
        "idx_evidence_run",
        "CREATE INDEX IF NOT EXISTS idx_evidence_run ON evidence_events (run_id)",
    ),
    (
        # Episode and tool appraisals are always read back by episode_id.
        "idx_appraisals_episode",
        "CREATE INDEX IF NOT EXISTS idx_appraisals_episode "
        "ON appraisals (episode_id, status, created_at)",
    ),
    (
        "idx_tool_ops_run",
        "CREATE INDEX IF NOT EXISTS idx_tool_ops_run ON tool_operations (run_id, created_at)",
    ),
    (
        # recent_tool_evidence keeps rowid DESC semantics so the newest records
        # win without a temp sort. The revision key narrows the scan to the
        # current memory fence instead of walking forgotten generations.
        "idx_interaction_evidence_revision",
        "CREATE INDEX IF NOT EXISTS idx_interaction_evidence_revision "
        "ON interaction_evidence (memory_revision)",
    ),
    (
        # Prompt reads only active agreements from the current memory fence and
        # preserve their declaration order.
        "idx_relationship_agreements_prompt",
        "CREATE INDEX IF NOT EXISTS idx_relationship_agreements_prompt "
        "ON relationship_agreements (status, memory_revision, created_at)",
    ),
    (
        # history() filters by conversation and walks rowid DESC. Indexing the
        # conversation alone lets SQLite seek to that conversation and read
        # rowids in index order; adding created_at would force a sort instead.
        "idx_messages_conversation",
        "CREATE INDEX IF NOT EXISTS idx_messages_conversation "
        "ON messages (conversation_id)",
    ),
    (
        "idx_messages_run",
        "CREATE INDEX IF NOT EXISTS idx_messages_run ON messages (run_id)",
    ),
    (
        "idx_runs_conversation",
        "CREATE INDEX IF NOT EXISTS idx_runs_conversation "
        "ON runs (conversation_id, started_at)",
    ),
    (
        # Restart recovery scans runs for unfinished statuses on every start.
        # Almost every historical row is 'complete', so status is selective.
        "idx_runs_status",
        "CREATE INDEX IF NOT EXISTS idx_runs_status ON runs (status, started_at)",
    ),
    (
        "idx_outbox_pending",
        "CREATE INDEX IF NOT EXISTS idx_outbox_pending "
        "ON index_outbox (space_id, state, created_at)",
    ),
    (
        "idx_emb_cache_lookup",
        "CREATE INDEX IF NOT EXISTS idx_emb_cache_lookup "
        "ON embedding_cache (space_id, generation, target_id)",
    ),
    (
        # MAX(created_at) is part of the lineage state digest (lineage.get) and
        # "created_at > :t" is the restore-safety scan. Without this index both
        # read every message row: measured 3.6 ms and 3.2 ms at 20000 messages,
        # against 0.9 ms and 1.3 ms with it. It also serves the model-context
        # history query, which orders by rowid.
        "idx_messages_created_at",
        "CREATE INDEX IF NOT EXISTS idx_messages_created_at ON messages (created_at)",
    ),
    (
        # The entity_exact route compares lower(object) and lower(subject). Without
        # an index on the expression SQLite scans every assertion, so retrieval
        # degrades as the fact database grows (measured: 0.32 ms at 500 facts,
        # 2.48 ms at 5000). With these it stays flat at ~0.3 ms.
        "idx_assertions_lower_object",
        "CREATE INDEX IF NOT EXISTS idx_assertions_lower_object ON assertions(lower(object))",
    ),
    (
        "idx_assertions_lower_subject",
        "CREATE INDEX IF NOT EXISTS idx_assertions_lower_subject ON assertions(lower(subject))",
    ),
    (
        "idx_shared_projects_updated",
        "CREATE INDEX IF NOT EXISTS idx_shared_projects_updated "
        "ON shared_projects (updated_at)",
    ),
    (
        "idx_project_artifacts_version",
        "CREATE INDEX IF NOT EXISTS idx_project_artifacts_version "
        "ON project_artifacts (project_id, version)",
    ),
    (
        "idx_project_contributions_recent",
        "CREATE INDEX IF NOT EXISTS idx_project_contributions_recent "
        "ON project_contributions (project_id, created_at)",
    ),
    (
        "idx_project_questions_status",
        "CREATE INDEX IF NOT EXISTS idx_project_questions_status "
        "ON project_questions (project_id, status, created_at)",
    ),
    (
        "idx_project_decisions_status",
        "CREATE INDEX IF NOT EXISTS idx_project_decisions_status "
        "ON project_decisions (project_id, status, created_at)",
    ),
    (
        "idx_project_decisions_recent",
        "CREATE INDEX IF NOT EXISTS idx_project_decisions_recent "
        "ON project_decisions (project_id, created_at)",
    ),
    (
        "idx_project_next_steps_status",
        "CREATE INDEX IF NOT EXISTS idx_project_next_steps_status "
        "ON project_next_steps (project_id, status, updated_at)",
    ),
    (
        "idx_project_next_steps_recent",
        "CREATE INDEX IF NOT EXISTS idx_project_next_steps_recent "
        "ON project_next_steps (project_id, updated_at)",
    ),
    (
        "idx_shared_projects_source_evidence",
        "CREATE INDEX IF NOT EXISTS idx_shared_projects_source_evidence "
        "ON shared_projects (source_evidence_id)",
    ),
    (
        "idx_project_artifacts_source_evidence",
        "CREATE INDEX IF NOT EXISTS idx_project_artifacts_source_evidence "
        "ON project_artifacts (source_evidence_id)",
    ),
    (
        "idx_project_contributions_source_evidence",
        "CREATE INDEX IF NOT EXISTS idx_project_contributions_source_evidence "
        "ON project_contributions (source_evidence_id)",
    ),
    (
        "idx_project_questions_source_evidence",
        "CREATE INDEX IF NOT EXISTS idx_project_questions_source_evidence "
        "ON project_questions (source_evidence_id)",
    ),
    (
        "idx_project_decisions_source_evidence",
        "CREATE INDEX IF NOT EXISTS idx_project_decisions_source_evidence "
        "ON project_decisions (source_evidence_id)",
    ),
    (
        "idx_project_next_steps_source_evidence",
        "CREATE INDEX IF NOT EXISTS idx_project_next_steps_source_evidence "
        "ON project_next_steps (source_evidence_id)",
    ),
    (
        "idx_relationship_agreements_source_evidence",
        "CREATE INDEX IF NOT EXISTS idx_relationship_agreements_source_evidence "
        "ON relationship_agreements (source_evidence_id)",
    ),
    (
        "idx_initiative_candidates_source_evidence",
        "CREATE INDEX IF NOT EXISTS idx_initiative_candidates_source_evidence "
        "ON initiative_candidates (source_evidence_id)",
    ),
)

# A derived index can be listed before the migration that adds one of its columns
# when an older/partial schema is being upgraded. The migration runner must skip
# that index until the prerequisite column exists, then the post-migration
# reconciliation creates it on the same or next start.
_HOTPATH_INDEX_REQUIREMENTS: dict[str, tuple[str, str]] = {
    "idx_interaction_evidence_revision": ("interaction_evidence", "memory_revision"),
    "idx_relationship_agreements_prompt": ("relationship_agreements", "memory_revision"),
    "idx_shared_projects_updated": ("shared_projects", "updated_at"),
    "idx_project_artifacts_version": ("project_artifacts", "project_id"),
    "idx_project_contributions_recent": ("project_contributions", "project_id"),
    "idx_project_questions_status": ("project_questions", "project_id"),
    "idx_project_decisions_status": ("project_decisions", "project_id"),
    "idx_project_decisions_recent": ("project_decisions", "project_id"),
    "idx_project_next_steps_status": ("project_next_steps", "project_id"),
    "idx_project_next_steps_recent": ("project_next_steps", "project_id"),
    "idx_shared_projects_source_evidence": ("shared_projects", "source_evidence_id"),
    "idx_project_artifacts_source_evidence": (
        "project_artifacts",
        "source_evidence_id",
    ),
    "idx_project_contributions_source_evidence": (
        "project_contributions",
        "source_evidence_id",
    ),
    "idx_project_questions_source_evidence": (
        "project_questions",
        "source_evidence_id",
    ),
    "idx_project_decisions_source_evidence": (
        "project_decisions",
        "source_evidence_id",
    ),
    "idx_project_next_steps_source_evidence": (
        "project_next_steps",
        "source_evidence_id",
    ),
    "idx_relationship_agreements_source_evidence": (
        "relationship_agreements",
        "source_evidence_id",
    ),
    "idx_initiative_candidates_source_evidence": (
        "initiative_candidates",
        "source_evidence_id",
    ),
}


async def _hotpath_index_is_available(conn, name: str) -> bool:  # type: ignore[no-untyped-def]
    requirement = _HOTPATH_INDEX_REQUIREMENTS.get(name)
    if requirement is None:
        return True
    table, column = requirement
    return column in {
        row[1] for row in (await conn.execute(text(f"PRAGMA table_info({table})"))).all()
    }


async def _apply_0024_hotpath_indexes(conn) -> None:  # type: ignore[no-untyped-def]
    """Add the indexes the runtime hot paths rely on.

    Indexes are derived state: dropping and recreating them changes no row and
    no result, so this migration is safe to replay. SQLite has no
    "CREATE INDEX IF NOT EXISTS ... WHERE NOT EXISTS" for the sqlite_master
    lookup, but the IF NOT EXISTS form already skips the build when present.
    """
    for _name, statement in _HOTPATH_INDEXES:
        if await _hotpath_index_is_available(conn, _name):
            await conn.execute(text(statement))


_ASSERTION_SALIENCE_INDEXES: tuple[tuple[str, str], ...] = (
    (
        "idx_assertion_salience_active",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_assertion_salience_active "
        "ON assertion_salience(assertion_id) WHERE status = 'active'",
    ),
)


async def _apply_0025_assertion_salience(conn) -> None:  # type: ignore[no-untyped-def]
    """Evidence-linked, revisioned explicit importance signals for assertions."""
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS assertion_salience (
                salience_id TEXT PRIMARY KEY,
                assertion_id TEXT NOT NULL REFERENCES assertions(id),
                level INTEGER NOT NULL CHECK(level BETWEEN 0 AND 2),
                basis TEXT NOT NULL CHECK(basis IN (
                    'explicit_importance', 'explicit_boundary', 'explicit_deemphasis'
                )),
                source_evidence_id TEXT NOT NULL REFERENCES evidence_events(id),
                status TEXT NOT NULL DEFAULT 'active' CHECK(status IN (
                    'active', 'superseded', 'invalidated'
                )),
                created_at TEXT NOT NULL
            )
            """
        )
    )
    for _name, statement in _ASSERTION_SALIENCE_INDEXES:
        await conn.execute(text(statement))


async def _apply_0026_shared_project_lifecycle(conn) -> None:  # type: ignore[no-untyped-def]
    """Typed shared-project lifecycle metadata and bounded-history tables (11.5)."""

    for table, column, declaration in (
        ("shared_projects", "shared_goal", "TEXT NOT NULL DEFAULT ''"),
        ("shared_projects", "participant_roles_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("shared_projects", "waiting_on", "TEXT"),
        ("shared_projects", "source_evidence_id", "TEXT"),
        ("shared_projects", "state_revision", "INTEGER NOT NULL DEFAULT 0"),
        ("project_artifacts", "kind", "TEXT NOT NULL DEFAULT 'story'"),
        ("project_artifacts", "status", "TEXT NOT NULL DEFAULT 'recorded'"),
        ("project_artifacts", "source_evidence_id", "TEXT"),
        ("project_artifacts", "state_revision", "INTEGER NOT NULL DEFAULT 0"),
        ("project_contributions", "kind", "TEXT NOT NULL DEFAULT 'story'"),
        ("project_contributions", "status", "TEXT NOT NULL DEFAULT 'recorded'"),
        ("project_contributions", "source_evidence_id", "TEXT"),
        ("project_contributions", "state_revision", "INTEGER NOT NULL DEFAULT 0"),
        ("project_questions", "actor", "TEXT NOT NULL DEFAULT 'user'"),
        ("project_questions", "source_evidence_id", "TEXT"),
        ("project_questions", "state_revision", "INTEGER NOT NULL DEFAULT 0"),
        ("project_questions", "resolved_at", "TEXT"),
        ("relationship_agreements", "actor", "TEXT NOT NULL DEFAULT 'user'"),
        ("relationship_agreements", "source_evidence_id", "TEXT"),
        ("relationship_agreements", "superseded_at", "TEXT"),
        ("initiative_candidates", "source_evidence_id", "TEXT"),
    ):
        await _ensure_column(conn, table, column, declaration)

    for statement in _split_statements(
        """
        CREATE TABLE IF NOT EXISTS project_decisions (
            decision_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            question TEXT NOT NULL,
            selected_option TEXT NOT NULL,
            rationale TEXT NOT NULL DEFAULT '',
            actor TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'proposed',
            source_evidence_id TEXT,
            state_revision INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS project_next_steps (
            next_step_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            text TEXT NOT NULL,
            actor TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'proposed',
            waiting_on TEXT,
            source_evidence_id TEXT,
            state_revision INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT
        );
        """
    ):
        await conn.execute(text(statement))


async def _apply_0027_project_source_propagation(conn) -> None:  # type: ignore[no-untyped-def]
    """Add source lineage to initiative candidates (11.5 forget boundary)."""

    await _ensure_column(
        conn,
        "initiative_candidates",
        "source_evidence_id",
        "TEXT",
    )


async def _apply_0028_initiative_surface_gate(conn) -> None:  # type: ignore[no-untyped-def]
    """Surface-gate columns for proactive initiative candidates (11.5).

    The arbiter needs to know when a candidate was last surfaced (cooldown),
    how many times it surfaced today (daily budget) and how often a user turn
    preempted it (defer, not lose). Cooldown/budget/quiet-hours rules live in
    the typed arbiter, not in SQL.
    """

    for table, column, declaration in (
        ("initiative_candidates", "surfaced_at", "TEXT"),
        ("initiative_candidates", "surface_count", "INTEGER NOT NULL DEFAULT 0"),
        ("initiative_candidates", "preempt_count", "INTEGER NOT NULL DEFAULT 0"),
        ("initiative_candidates", "last_preempted_at", "TEXT"),
    ):
        await _ensure_column(conn, table, column, declaration)

    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS idx_initiative_candidates_state_surfaced "
            "ON initiative_candidates (state, surfaced_at)"
        )
    )


async def _apply_0029_joint_attention_copresence(conn) -> None:  # type: ignore[no-untyped-def]
    """Joint-attention sessions and copresence modes (11.8).

    The truth boundary is schema-level: ``joint_ack_evidence_id`` is the only
    path into ``jointly_attending``, so weak context signals can never claim a
    shared experience (joint-attention-copresence-v1 section 2).
    """

    for statement in _split_statements(
        """
        CREATE TABLE IF NOT EXISTS joint_attention_sessions (
            session_id TEXT PRIMARY KEY,
            target_ref TEXT NOT NULL,
            target_type TEXT NOT NULL,
            initiator TEXT NOT NULL DEFAULT 'companion',
            purpose TEXT NOT NULL DEFAULT '',
            user_ack_state TEXT NOT NULL DEFAULT 'awaiting_ack',
            joint_ack_evidence_id TEXT,
            shared_context TEXT NOT NULL DEFAULT '{}',
            started_at TEXT NOT NULL,
            last_joint_signal TEXT,
            status TEXT NOT NULL DEFAULT 'awaiting_ack'
        );

        CREATE INDEX IF NOT EXISTS idx_joint_attention_status
            ON joint_attention_sessions (status, started_at);

        CREATE TABLE IF NOT EXISTS joint_ack_evidence (
            evidence_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            user_action TEXT NOT NULL,
            target_ref TEXT NOT NULL,
            target_revision TEXT NOT NULL DEFAULT '',
            explicitness TEXT NOT NULL DEFAULT 'explicit',
            valid_from TEXT NOT NULL,
            valid_until TEXT,
            source_event_id TEXT,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_joint_ack_session
            ON joint_ack_evidence (session_id, created_at);

        CREATE TABLE IF NOT EXISTS copresence_sessions (
            session_id TEXT PRIMARY KEY,
            mode TEXT NOT NULL,
            declared_activity TEXT NOT NULL DEFAULT '',
            interaction_level TEXT NOT NULL DEFAULT 'ambient',
            started_at TEXT NOT NULL,
            ended_at TEXT,
            end_reason TEXT,
            status TEXT NOT NULL DEFAULT 'active'
        );

        CREATE INDEX IF NOT EXISTS idx_copresence_status
            ON copresence_sessions (status, started_at);
        """
    ):
        await conn.execute(text(statement))


async def _apply_0031_companion_project_owner(conn) -> None:  # type: ignore[no-untyped-def]
    """Owner semantics and explicit consent for companion-owned projects (11.5).

    Existing rows are ``shared`` (共同项目) and keep today's behaviour; nothing about
    a user-owned project changes.  ``companion`` rows are the companion's own work,
    which only exist after the user granted consent and stop advancing the moment
    that consent is revoked.  The consent ledger is append-only and resolved by
    insertion order (rowid), not by timestamp plus a random tie-break: same-tick
    grant/revoke pairs must resolve deterministically.
    """

    await _ensure_column(conn, "shared_projects", "owner", "TEXT NOT NULL DEFAULT 'shared'")

    # A single statement, so it goes through as one literal (multi-statement DDL
    # is what needs _split_statements; see migration 0026).
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS companion_project_consents (
                consent_id TEXT PRIMARY KEY,
                action TEXT NOT NULL CHECK (action IN ('grant', 'revoke')),
                source_evidence_id TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0032_activity_step_runtime(conn) -> None:  # type: ignore[no-untyped-def]
    """Step / attempt / budget rows for one recoverable unit of her own work (11.5 R1).

    A *step* is one logical unit of work with a fixed input baseline; an *attempt*
    is one try at it. They are separate rows on purpose: a retry after an
    interruption must be a new attempt, while a step that already succeeded can
    never produce a second version (design INV-01). The step therefore carries the
    durable success pointer and the attempt carries the phase.

    Two invariants are pushed into SQLite rather than into application code:

    - ``UNIQUE(step_id, attempt_no)`` plus the conditional unique index over
      non-terminal phases means two workers cannot both believe they own the live
      attempt, even if the in-process guard is bypassed (design RT-04).
    - ``completed_artifact_id`` is written in the same transaction as the artifact
      and the project revision, so "succeeded" can never exist without a real
      artifact to point at (design INV-05).

    ``request_digest``/``idempotency_key`` are local comparison values only: the
    same key with the same digest replays the original step, a different digest is
    a conflict. No secret or raw user text is stored in either (design §4.1).
    """

    for statement in (
        """
        CREATE TABLE IF NOT EXISTS activity_steps (
            step_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            actor TEXT NOT NULL,
            activity_kind TEXT NOT NULL,
            trigger TEXT NOT NULL,
            idempotency_key TEXT NOT NULL,
            request_digest TEXT NOT NULL,
            expected_project_revision INTEGER NOT NULL,
            input_refs_json TEXT NOT NULL DEFAULT '[]',
            proposal_id TEXT,
            completed_artifact_id TEXT,
            cancelled_at TEXT,
            created_at TEXT NOT NULL
        )
        """,
        # One step per (project, actor, key). The actor is part of the scope so a
        # user-triggered step and a companion-triggered step cannot collide on a
        # key the other side happened to generate.
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_activity_steps_idempotency
        ON activity_steps (project_id, actor, idempotency_key)
        """,
        "CREATE INDEX IF NOT EXISTS ix_activity_steps_project "
        "ON activity_steps (project_id, created_at)",
        """
        CREATE TABLE IF NOT EXISTS activity_attempts (
            attempt_id TEXT PRIMARY KEY,
            step_id TEXT NOT NULL,
            attempt_no INTEGER NOT NULL,
            phase TEXT NOT NULL CHECK (phase IN (
                'queued', 'reserved', 'dispatched', 'running',
                'succeeded', 'failed', 'cancelled', 'interrupted'
            )),
            reason_code TEXT,
            authority_stamp TEXT,
            runtime_instance_id TEXT NOT NULL,
            expected_project_revision INTEGER NOT NULL,
            result_ref TEXT,
            state_seq INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            started_at TEXT,
            ended_at TEXT
        )
        """,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_activity_attempts_no "
        "ON activity_attempts (step_id, attempt_no)",
        # At most one live attempt per step. A terminal row leaves the index, so
        # the next attempt can be created without dropping a constraint.
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_activity_attempts_live
        ON activity_attempts (step_id)
        WHERE phase IN ('queued', 'reserved', 'dispatched', 'running')
        """,
        "CREATE INDEX IF NOT EXISTS ix_activity_attempts_phase "
        "ON activity_attempts (phase, created_at)",
        """
        CREATE TABLE IF NOT EXISTS activity_budget_entries (
            reservation_id TEXT PRIMARY KEY,
            attempt_id TEXT NOT NULL,
            dimension TEXT NOT NULL,
            scope TEXT NOT NULL,
            period_id TEXT NOT NULL,
            reserved_units INTEGER NOT NULL DEFAULT 0,
            charged_units INTEGER NOT NULL DEFAULT 0,
            accounting_state TEXT NOT NULL CHECK (accounting_state IN (
                'reserved', 'settled', 'unknown', 'released'
            )),
            created_at TEXT NOT NULL,
            settled_at TEXT
        )
        """,
        # One row per attempt/dimension/scope/period, so re-reserving the same
        # budget cannot silently double-count.
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_activity_budget_entry
        ON activity_budget_entries (attempt_id, dimension, scope, period_id)
        """,
        "CREATE INDEX IF NOT EXISTS ix_activity_budget_usage "
        "ON activity_budget_entries (scope, period_id, accounting_state)",
    ):
        await conn.execute(text(statement))


async def _apply_0033_step_catchup_index(conn) -> None:  # type: ignore[no-untyped-def]
    """Index for the step catch-up query (11.5 B4, multi-window consistency).

    A client that reconnects after missing a `project.step.state` broadcast asks
    "what changed since I last looked?". Answering that from
    ``activity_attempts.ended_at`` is a sort over every attempt ever made, which
    is fine at test scale and wrong at 50k rows.

    Deliberately an index and not an event log: SQLite is the single source of
    truth, so a second copy of step history would be a thing that can disagree
    with the first. The query re-reads the authoritative rows instead.
    """

    for statement in (
        # Terminal moments, newest first. Partial: only settled attempts can ever
        # be reported as a finished step, so queued/running rows stay out of the
        # index entirely rather than being filtered after the fact.
        "CREATE INDEX IF NOT EXISTS ix_activity_attempts_ended "
        "ON activity_attempts (ended_at) WHERE ended_at IS NOT NULL",
    ):
        await conn.execute(text(statement))


async def _apply_0034_autonomy_config_ledger(conn) -> None:  # type: ignore[no-untyped-def]
    """Append-only ledger of autonomy switch and budget decisions (11.5 B4 R12).

    The switch used to live only in ``SORA_AUTONOMY_ENABLED`` and could only
    change with a restart, which left "stop her now" and "she may start" with no
    user-reachable answer. The ledger mirrors the consent gate
    (``companion_project_consents``): each row is an event with its evidence, so
    "why did she start acting on her own" points at a row, not at an
    environment variable nobody can see.

    Fold semantics, resolved by rowid (same-tick writes must resolve
    deterministically, not by clock): ``enabled`` and the allowed hours are the
    complete resulting policy of that event and always overwrite; a ``None``
    budget dimension means "not part of this decision" and inherits the value
    in force, so a budget the client did not mention can never silently become
    unbounded.
    """

    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS autonomy_config_events (
                event_id TEXT PRIMARY KEY,
                enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
                allowed_start_hour INTEGER NOT NULL CHECK (
                    allowed_start_hour BETWEEN 0 AND 23
                ),
                allowed_end_hour INTEGER NOT NULL CHECK (
                    allowed_end_hour BETWEEN 0 AND 23
                ),
                request_count INTEGER,
                input_tokens INTEGER,
                output_tokens INTEGER,
                source_evidence_id TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0035_reflection_provisional(conn) -> None:  # type: ignore[no-untyped-def]
    """Provisional marker for reflections (C3-a: 待确认观点 vs 权威成长).

    A reflection written from real work (a finished step) is a *candidate*:
    the fact that something happened is evidence, but reading it as growth
    needs a person to look at it. ``provisional=1`` rows exist, stay visible
    for review, and are excluded from the authoritative read the prompt
    consumes until promoted -- without the marker, "she finished a step"
    would silently become "she is growing" in the model's eyes.
    """

    await _ensure_column(conn, "reflections", "provisional", "INTEGER NOT NULL DEFAULT 0")


async def _apply_0036_reflection_archive_index(conn) -> None:  # type: ignore[no-untyped-def]
    """Partial index for the retention policy's live-row lookups (11.9).

    Measured at a real backlog (50k reflection rows, 2/3 of them still active):
    the archive policy reads `COUNT(*) WHERE status='active'` and then
    `... WHERE status='active' ORDER BY created_at ASC LIMIT n`. Without an index
    the first is a full table scan and the second adds a temp B-tree sort of the
    whole live set -- both run on every retention pass, forever, because
    archiving keeps dead rows on purpose.

    Partial rather than composite: capacity archiving only ever looks at live
    rows, so `invalidated`/`archived` history does not belong in the index at all.
    """

    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS idx_reflections_active_created "
            "ON reflections (created_at) WHERE status = 'active'"
        )
    )


async def _apply_0037_care_preference_status(conn) -> None:  # type: ignore[no-untyped-def]
    """Status column for care_preferences (A1: care 来源传播).

    The care owner writes through the cognitive commit, so ``commit_traces``
    already records each inserted ``pref_id`` against the turn's evidence --
    the same lineage the world/culture/inner closures run on. What the table
    never had is a lifecycle state: a forgotten source could not close the
    preference, and「我对 X 敏感」kept reaching the prompt after the user
    erased the evidence it came from. Rows default to ``active``; the closure
    (trace_change_ids, sources.py) moves them to ``forgotten`` and blanks the
    text, and the read face filters on the status.
    """

    await _ensure_column(conn, "care_preferences", "status", "TEXT NOT NULL DEFAULT 'active'")


async def _apply_0038_entity_alias_source(conn) -> None:  # type: ignore[no-untyped-def]
    """Source-evidence column for entity_aliases (A1: entity 来源传播).

    Entities are derived per turn from name predicates after the cognitive
    commit (``_post_commit_derived``), so unlike care there is no commit trace
    to close on. The alias row is exactly one derivation event, so its lineage
    is a nullable ``source_evidence_id``: forgetting that evidence deletes the
    alias and closes the entity only when no other alias keeps it alive.
    Pre-existing rows and IPC ``ENTITY_RESOLVE`` writes stay NULL (no account
    to close on -- the slice doc records that boundary).
    """

    await _ensure_column(conn, "entity_aliases", "source_evidence_id", "TEXT")


async def _apply_0039_step_checkpoint(conn) -> None:  # type: ignore[no-untyped-def]
    """Checkpoint columns on activity_attempts (B4 收尾: interrupted work stays visible).

    A step attempt whose commit was refused (preemption, consent change, a
    forgotten source) or whose generation was cut off by the wall-clock deadline
    used to discard its text entirely: the user saw "interrupted" and nothing
    else, even though the call may already have been paid for. These columns
    keep that partial output as attempt-scoped derived data -- not an artifact,
    not a fact, never auto-resumed. The read face redacts the content when the
    step's declared sources are no longer live (same principle as F-4), and the
    content is length-bounded at write time. Design:
    docs/compose/spec/step-checkpoint-design-20261009.md.
    """

    await _ensure_column(conn, "activity_attempts", "checkpoint_kind", "TEXT")
    await _ensure_column(conn, "activity_attempts", "checkpoint_content", "TEXT")
    await _ensure_column(
        conn, "activity_attempts", "checkpoint_truncated", "INTEGER NOT NULL DEFAULT 0"
    )
    await _ensure_column(conn, "activity_attempts", "checkpoint_at", "TEXT")


async def _apply_0044_goal_reason(conn) -> None:  # type: ignore[no-untyped-def]
    """A reason column on goals (goals-life §4).

    §4 declares six terminal states and then says 「失败和放弃有原因，不能
    为了叙事假装完成」. Without a column to hold that reason the sentence
    cannot be implemented at all: a goal that failed had exactly two options
    -- leave it active and pretend it was still moving, or delete it.

    NULL rather than NOT NULL because most goals are not in a terminal state,
    and because `blocked` may be recorded before its cause is known. The
    write path is where the discipline lives: `GoalLifeStore.set_goal_status`
    refuses `failed`/`abandoned` without a non-empty reason, so this column
    records why rather than defaulting to an empty string that would read as
    "no reason, no problem".

    Its own migration, not a line inside 0011: existing databases never re-run
    0011, so an ALTER buried there would give fresh databases the column and
    leave every installed one without it -- the worst shape of drift.
    """

    await _ensure_column(conn, "goals", "reason", "TEXT")


async def _apply_0045_goal_types(conn) -> None:  # type: ignore[no-untyped-def]
    """Rewrite goals.kind onto goals-life §3's vocabulary (§16's 「五层中的」).

    ``kind`` arrived in 0011 as ``project/habit/curiosity`` and was never read
    by any code path -- written, stored, displayed, never branched on. §3
    names the types Project/Activity/Action (§16 asks for those three of the
    five), so this renames the two that do not match and drops ``curiosity``
    into ``project``: a curiosity-driven goal is still a completable outcome.

    A rewrite is one-way -- the old value is lost, not archived. Accepted on
    purpose: nothing ever read it, so ``habit -> activity`` is a correction of
    the name rather than a change of meaning. The write path now refuses
    anything outside the new set, which is what keeps the old vocabulary from
    re-entering through a stale client.
    """

    await conn.execute(
        text("UPDATE goals SET kind = 'activity' WHERE kind = 'habit'")
    )
    await conn.execute(
        text("UPDATE goals SET kind = 'project' WHERE kind = 'curiosity'")
    )


async def _apply_0046_goal_parent(conn) -> None:  # type: ignore[no-untyped-def]
    """A parent_id column on goals (goals-life §3's tree).

    §3 lists five goal types as a strict ladder -- Value (long direction)
    → Development (mid growth) → Project (finishable outcome) → Activity
    (current task) → Action (next step) -- and the Goal field block names
    ``parent_id`` as the link. 0011 shipped none of that: the table got
    ``kind`` as a dead enum (fixed by 0045) and no way to hang anything
    under anything. The comment on ``GOAL_TYPES`` recorded the gap
    explicitly: the two tree-only types need parent_id "which does not
    exist because nothing reads a tree yet".

    NULL for every existing row: a goal created before this migration is a
    root by construction, not by loss -- no parent link existed to lose.
    The write path enforces the structure (parent must exist; child's
    ladder position must be strictly lower), which also makes cycles
    impossible: a cycle would need an edge pointing upward at insert time.

    ActionGoal stays out: §16 asks for the five layers "中的" Project/
    Activity, and Action is a ``goal_steps`` row, not a goal. The column
    still exists so a future Action-as-goal does not need another ALTER.

    Own migration, not a line in 0011: existing databases never re-run
    0011 (same drift argument as 0044/0045).
    """

    await _ensure_column(conn, "goals", "parent_id", "TEXT")


async def _apply_0047_goal_owner(conn) -> None:  # type: ignore[no-untyped-def]
    """owner column on goals (goals-life §3: companion / user / shared).

    §3's Goal field block names ``owner``, and the sentence under the block
    is a product rule rather than a nicety: 「用户目标、她的目标和共同目标
    不能混成一个待办列表」. Without the column every goal lands in one
    undifferentiated pile -- exactly the mixing that line forbids -- and no
    reader could ever split them again.

    Existing rows are backfilled to ``companion``: the only writer so far
    has been her own goal path (``goal.create`` defaults to the same
    value), so those rows are hers by construction rather than by guess.
    There is no user-goal or shared-goal writer yet that could have
    produced anything else. The rewrite targets only NULL, so re-running
    with an owner already set never clobbers it.
    """

    await _ensure_column(conn, "goals", "owner", "TEXT")
    await conn.execute(
        text("UPDATE goals SET owner = 'companion' WHERE owner IS NULL")
    )


async def _apply_0048_goal_success_criteria(conn) -> None:  # type: ignore[no-untyped-def]
    """success_criteria column on goals (goals-life §3 field block / §4 gate).

    §3's Goal field block lists ``success_criteria`` among the fields, and
    §4 makes it load-bearing: 进入 accepted 需要「成功条件可理解」. Without
    the column there is nothing to be understandable, and the acceptance
    gate could not be checked even in principle.

    NULL for every existing row, and that is honest rather than a gap: the
    rows that predate this migration were all born on ``create_goal``'s
    fast path (straight to ``active``), which never asked for criteria.
    Backfilling a guess would be exactly the fabrication §4 forbids --
    only ``propose_goal`` writes criteria, from a proposal that carries
    one.
    """

    await _ensure_column(conn, "goals", "success_criteria", "TEXT")


async def _apply_0049_project_disagreements(conn) -> None:  # type: ignore[no-untyped-def]
    """project_disagreements table (goals-life §10 field block).

    §10's field block lists ``disagreements`` next to ``decisions`` and
    ``unresolved_questions``, and those two had tables while disagreements
    had nowhere to be written. The distinction the table preserves: a
    decision is a choice that was made; a disagreement is a divergence
    that is still standing between the two participants. §10's rule --
    需要用户选择时进入 waiting，不替用户决定 -- needs somewhere to record
    what the two sides actually disagree about, or "waiting" has no
    content and the project silently collapses into one person's plan.

    Shape mirrors ``project_decisions`` (0026): ``topic`` names what the
    divergence is about, ``position`` is the stance this row records, and
    ``actor`` is whose stance it is. Statuses are born ``open``; settling
    happens through the store's settle path, never at insert time.
    """

    for statement in _split_statements(
        """
        CREATE TABLE IF NOT EXISTS project_disagreements (
            disagreement_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            topic TEXT NOT NULL,
            position TEXT NOT NULL,
            actor TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            source_evidence_id TEXT,
            state_revision INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_project_disagreements_project
            ON project_disagreements (project_id, status, created_at)
        """
    ):
        await conn.execute(text(statement))


async def _apply_0050_life_day(conn) -> None:  # type: ignore[no-untyped-def]
    """life_day_events table (her-day slice).

    「她的一天」 is a record, not a narrative: one row per fact that already
    happened and is stored elsewhere (a finished step's artifact, a schedule
    exception that was recorded). It exists so the model can answer
    「你今天做了什么」 from data instead of inventing a day, and so the life
    card can show what she actually did. No row is ever written for an
    absence or a mood -- an empty day is honestly empty.
    """

    await ensure_life_day_tables(conn)


async def _apply_0054_inner_thought_source(conn) -> None:  # type: ignore[no-untyped-def]
    """inner_thoughts learns which step a draft of hers came from (P-42).

    A private thought that holds a draft of hers must stop being readable the
    moment the sources it stood on are forgotten -- the same rule the
    checkpoint's read face already follows (F-4 extended to partial results).
    Without this link there is nothing to check, and a forgotten fact keeps
    living in her private space.
    """

    await _ensure_column(conn, "inner_thoughts", "source_step_id", "TEXT")


async def _apply_0055_diary(conn) -> None:  # type: ignore[no-untyped-def]
    """Her diary: one entry per day (persona ruler's 日预算 1 篇/天, audit G-09).

    The table is written by the diary writer and read by the diary surface. The
    UNIQUE(day) is the budget: the second attempt for the same day is a no-op,
    so "one per day" is a schema fact, not a caller's promise.
    """

    await ensure_diary_tables(conn)


async def _apply_0062_curiosity_origin(conn) -> None:  # type: ignore[no-untyped-def]
    """P-240: whose idea a question was becomes a column, not a string compare.

    source stays free text (a producer rule id, or the literal person). The new
    column says the ORIGIN itself, with a CHECK keeping it to two values, so the
    shell cannot read a typo as hers.

    Historical rows are labelled by the TEXT their source already carried, never
    by the column being empty: adding a column gives existing rows its default,
    so a NULL test would find nothing (the lesson from 0061).
    """

    await _ensure_column(conn, "companion_curiosity", "origin_kind", "TEXT")
    await conn.execute(
        text(
            '''
            UPDATE companion_curiosity
            SET origin_kind = 'person'
            WHERE source = 'person'
              AND (origin_kind IS NULL OR origin_kind != 'person')
            '''
        )
    )


async def _apply_0063_assertion_retrieval_stats(conn) -> None:  # type: ignore[no-untyped-def]
    """断言的提取加固计数（市场调研 20261102 §3.1）。见 ensure_assertion_retrieval_stats_tables。"""

    await ensure_assertion_retrieval_stats_tables(conn)


async def ensure_assertion_retrieval_stats_tables(conn) -> None:  # type: ignore[no-untyped-def]
    """每条断言被选入上下文的次数与最近一次时间，只声明一次。

    强度 = log1p(次数) - 0.5 * log1p(距最近一次的小时数)，在排序时现算，
    不需要后台任务。计数与检索痕迹同事务写入；痕迹本身只供审计，
    聚合行才是排序依据，这样痕迹清理不会抹掉加固历史。
    """

    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS assertion_retrieval_stats (
                assertion_id TEXT PRIMARY KEY REFERENCES assertions(id),
                selected_count INTEGER NOT NULL DEFAULT 0 CHECK(selected_count >= 0),
                last_selected_at TEXT
            )
            """
        )
    )


async def _apply_0064_intention_followed_up(conn) -> None:  # type: ignore[no-untyped-def]
    """约定跟进审计（Starlit 借题）：她确实跟进过的承诺留下时间标记。

    跟进（她问了一句）与完成（用户做了）不同：标记后承诺仍 open，仍在
    计划视图里，只是不再被主动提醒。可空，历史行没有跟进记录。
    """

    await _ensure_column(conn, "prospective_intentions", "followed_up_at", "TEXT")


async def _apply_0061_diary_source_kind(conn) -> None:  # type: ignore[no-untyped-def]
    """P-211: "this page is a record, not her writing" becomes a column, not a convention.

    `source` has always been free text (a profile id, or the literal `record`). That made
    "is this her prose?" a comparison two files had to agree on. The new column says it
    directly, with a CHECK so no other value can exist in a database; historical rows are
    labelled from what their `source` already said.
    """

    await _ensure_column(conn, "diary_entries", "source_kind", "TEXT")
    # Label by what the OLD text already said, not by "the column is empty": adding the
    # column gives existing rows its default, so a NULL test would find nothing and every
    # historical record page would silently become "her prose" (the first version of this
    # migration did exactly that; the test caught it).
    await conn.execute(
        text(
            """
            UPDATE diary_entries
            SET source_kind = 'record'
            WHERE source = 'record'
              AND (source_kind IS NULL OR source_kind != 'record')
            """
        )
    )


async def _apply_0060_curiosity(conn) -> None:  # type: ignore[no-untyped-def]
    """她想知道的事 (product spec §2). See `ensure_curiosity_tables`."""

    await ensure_curiosity_tables(conn)


async def _apply_0059_message_seq(conn) -> None:  # type: ignore[no-untyped-def]
    """Number the messages that were written before anything numbered them (P-195).

    `messages.seq` has always been a column with a default of 0 and no caller that
    set it, so every historical row reads 0. That made the paging cursor useless:
    「看更早的」 could never find a page, and 「看上下文」 could not locate the lines
    around a hit (found by running the browser, not by the tests -- the tests seeded
    their own seqs).

    The backfill renumbers each conversation by the order the rows were written,
    which is `created_at` then `rowid`: the same order `history()` already reads in.
    Rows that already carry a positive seq are left alone, so a database that has
    been running since the insert-side fix keeps what it has.

    一次窗口函数（ROW_NUMBER OVER PARTITION BY conversation_id）完成全部
    编号，语义与「数一遍每行之前的行数」逐位相同（含自身，所以从 1 起；
    conversation_id 为 NULL 的行同属一个分区，编号照常成立）。逐行相关
    子查询是 O(n²)：两万条消息的存量库会把一次启动迁移拖到分钟级。
    """

    await conn.execute(
        text(
            """
            WITH ranked AS (
                SELECT id, ROW_NUMBER() OVER (
                    PARTITION BY conversation_id
                    ORDER BY created_at, rowid
                ) AS new_seq
                FROM messages
            )
            UPDATE messages
            SET seq = (SELECT new_seq FROM ranked WHERE ranked.id = messages.id)
            WHERE seq = 0
            """
        )
    )


async def _apply_0056_initiative_reason(conn) -> None:  # type: ignore[no-untyped-def]
    """Why she opened her mouth (audit G-11).

    A proactive line and a push notification differ in exactly one thing: the
    reason. The picker already has one (its trigger), but it died with the
    broadcast -- a reloaded history could only show the sentence, as if it had
    appeared from nowhere. The reason is stored on the message row so the shell
    can say "她先开口：你回来了。" before and after a restart.
    """

    await _ensure_column(conn, "messages", "initiative_reason", "TEXT")


async def _apply_0057_initiative_four_elements(conn) -> None:  # type: ignore[no-untyped-def]
    """The rest of the ruler's four candidate elements (audit G-11).

    product spec :128: candidates must carry **reason, related event, expiry and
    wanted outcome**. The reason shipped in 0056; these three columns carry the
    rest on the same row, so a proactive line can always answer "what made it,
    what was it tied to, when did it stop being true, and what did she want" --
    before and after a restart.
    """

    await _ensure_column(conn, "messages", "initiative_relates_to", "TEXT")
    await _ensure_column(conn, "messages", "initiative_expires_at", "TEXT")
    await _ensure_column(conn, "messages", "initiative_wanted_outcome", "TEXT")


async def _apply_0058_initiative_relates_text(conn) -> None:  # type: ignore[no-untyped-def]
    """What the related event actually WAS, in words (P-127).

    0057 stored the id of the landmark / commitment / reflection a candidate
    relates to. An id is not a sentence: the tooltip could only print
    `相关事件：4f3a...`, and the shell has no store to look it up. The readable
    text is resolved at the moment she speaks, while the source row is still at
    hand, and stored on the message -- the record of what she was referring to
    has to survive the landmark being taken back.

    Her private reflections are the one source whose text is NOT copied here:
    inner life does not leave the server by default, so that kind carries a
    generic phrase instead.
    """

    await _ensure_column(conn, "messages", "initiative_relates_to_text", "TEXT")


async def ensure_curiosity_tables(conn) -> None:  # type: ignore[no-untyped-def]
    """The curiosity DDL, declared once (migration 0060 AND the store's schema).

    P-203: 她想知道的事. The product spec (§2) has promised a queue of questions she
    wants to ask later since the beginning; until now nothing stored one. A question is
    a row, not a memory: it may be asked (status `asked`) or dropped (`dropped`), and
    only `open` rows are offered to her.
    """

    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS companion_curiosity (
                id TEXT PRIMARY KEY,
                text TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT '',
                -- P-240: whose idea it was, as a CONSTRAINT rather than a string
                -- comparison in the shell. Two values, or the insert fails.
                origin_kind TEXT NOT NULL DEFAULT 'her'
                    CHECK (origin_kind IN ('her', 'person')),
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL,
                decided_at TEXT
            )
            """
        )
    )


async def ensure_diary_tables(conn) -> None:  # type: ignore[no-untyped-def]
    """The diary DDL, declared once (migration 0055 AND DiaryStore.ensure_schema)."""

    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS diary_entries (
                id TEXT PRIMARY KEY,
                day TEXT NOT NULL UNIQUE,
                stage TEXT NOT NULL DEFAULT '',
                mood TEXT NOT NULL DEFAULT '',
                activity TEXT NOT NULL DEFAULT '',
                anchors_json TEXT NOT NULL DEFAULT '[]',
                content TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT '',
                source_kind TEXT NOT NULL DEFAULT 'written'
                    CHECK (source_kind IN ('written', 'record')),
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def ensure_life_day_tables(conn) -> None:  # type: ignore[no-untyped-def]
    """Idempotent life_day DDL; the one place it is declared.

    Run by migration 0050 AND by LifeDayStore.ensure_schema, like
    ensure_companion_life_tables (the single-source rule).
    """

    for statement in _split_statements(
        """
        CREATE TABLE IF NOT EXISTS life_day_events (
            event_id TEXT PRIMARY KEY,
            day TEXT NOT NULL,
            kind TEXT NOT NULL,
            summary TEXT NOT NULL,
            project_id TEXT,
            origin TEXT NOT NULL DEFAULT 'companion',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_life_day_events_day
            ON life_day_events (day, created_at)
        """
    ):
        await conn.execute(text(statement))


async def ensure_audience_identity_tables(conn) -> None:  # type: ignore[no-untyped-def]
    """观众识别的 DDL；它在这里只声明一次。

    这张表刻意只有计数与显示名：观众说过的话留在内存池里随进程消失，这里记的是
    「这个人来过几次」——足够让她说「欢迎回来」，不足以复原任何一条留言。
    """

    for statement in _split_statements(
        """
        CREATE TABLE IF NOT EXISTS audience_identities (
            platform TEXT NOT NULL,
            sender TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            seen_count INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (platform, sender)
        );

        CREATE INDEX IF NOT EXISTS idx_audience_identities_recent
            ON audience_identities (platform, last_seen_at)
        """
    ):
        await conn.execute(text(statement))


async def _apply_0065_audience_identity(conn) -> None:  # type: ignore[no-untyped-def]
    """观众识别（G7）：默认关，只在用户打开之后才会有行。"""

    await ensure_audience_identity_tables(conn)

async def ensure_song_tables(conn) -> None:  # type: ignore[no-untyped-def]
    """曲库的 DDL；它在这里只声明一次。

    歌词时间轴与伴奏同住一行：一首歌是一个整体，拆成两张表只会让「这一行的歌词
    配的是哪一段伴奏」变成一个需要 join 才能回答的问题。
    """

    for statement in _split_statements(
        """
        CREATE TABLE IF NOT EXISTS songs (
            song_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            lines_json TEXT NOT NULL,
            accompaniment_key TEXT NOT NULL DEFAULT '',
            license_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    ):
        await conn.execute(text(statement))


async def _apply_0066_songs(conn) -> None:  # type: ignore[no-untyped-def]
    """曲库（G4）：她唱过的与准备唱的。"""

    await ensure_song_tables(conn)


async def _apply_0067_turn_origin(conn) -> None:  # type: ignore[no-untyped-def]
    """消息来源标记：水群回合的记忆与提示词守卫按它判断。"""

    await _ensure_column(conn, "messages", "turn_origin", "TEXT")


async def ensure_memory_scope_map(conn) -> None:  # type: ignore[no-untyped-def]
    """记忆作用域映射：断言与记忆对象所属世界。"""

    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS memory_scope_map (
                item_id TEXT PRIMARY KEY,
                scope TEXT NOT NULL DEFAULT 'private',
                privacy TEXT NOT NULL DEFAULT 'private',
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0068_memory_scope_map(conn) -> None:  # type: ignore[no-untyped-def]
    await ensure_memory_scope_map(conn)


async def ensure_native_memory_suppressions(conn) -> None:  # type: ignore[no-untyped-def]
    """native provider 的抑制主题：只影响读取，事实本身不动。"""

    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS native_memory_suppressions (
                id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                scope TEXT NOT NULL DEFAULT 'private',
                created_at TEXT NOT NULL
            )
            """
        )
    )


async def _apply_0070_memory_suppressions(conn) -> None:  # type: ignore[no-untyped-def]
    await ensure_native_memory_suppressions(conn)


async def ensure_share_learning_tables(conn) -> None:  # type: ignore[no-untyped-def]
    """B站分享学习任务的 DDL；它在这里只声明一次（迁移 0071 与 store 共用）。

    一行一条用户分享的视频链接。video_key 是链接的稳定标识（BV/av/ep/短链），
    UNIQUE 约束承担「同一链接只学一次」；video_id 是解析后的视频标识，用于
    短链与直链指向同一视频时的二次去重。error 只存闭词汇，不存上游原文。
    """

    for statement in _split_statements(
        """
        CREATE TABLE IF NOT EXISTS share_learning_tasks (
            task_id TEXT PRIMARY KEY,
            video_key TEXT NOT NULL UNIQUE,
            source_url TEXT NOT NULL,
            page INTEGER NOT NULL DEFAULT 0,
            conversation_id TEXT NOT NULL,
            scope TEXT NOT NULL CHECK (scope IN ('private', 'group')),
            source_kind TEXT NOT NULL
                CHECK (source_kind IN ('private_share', 'group')),
            video_id TEXT,
            title TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'running', 'completed', 'skipped', 'failed')),
            error TEXT,
            claims_written INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_share_learning_tasks_status
            ON share_learning_tasks (status, created_at)
        """
    ):
        await conn.execute(text(statement))


async def _apply_0071_share_learning(conn) -> None:  # type: ignore[no-untyped-def]
    """B站分享学习：链接登记、取数状态与失败原因。"""

    await ensure_share_learning_tables(conn)


async def _apply_0072_retire_group_chat_world(conn) -> None:  # type: ignore[no-untyped-def]
    """退掉把群聊闲聊写成公开知识的旧条目；分享链接的来源是 URL，不受影响。"""

    await conn.execute(
        text(
            "UPDATE world_claims SET status = 'expired' "
            "WHERE source_kind = 'group' AND source_ref LIKE 'group:%' "
            "AND status = 'active'"
        )
    )


async def ensure_knowledge_candidate_tables(conn) -> None:  # type: ignore[no-untyped-def]
    """知识候选：抽取结果先隔离，通过后才进入世界知识。"""

    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS knowledge_candidates (
                candidate_id TEXT PRIMARY KEY,
                claim TEXT NOT NULL,
                evidence TEXT NOT NULL DEFAULT '',
                source_kind TEXT NOT NULL DEFAULT 'chat',
                source_ref TEXT NOT NULL DEFAULT '',
                conversation_id TEXT NOT NULL DEFAULT '',
                speaker_id TEXT NOT NULL DEFAULT '',
                speaker_name TEXT NOT NULL DEFAULT '',
                visibility TEXT NOT NULL DEFAULT 'private',
                confidence REAL NOT NULL DEFAULT 0.5,
                status TEXT NOT NULL DEFAULT 'candidate',
                reason TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                reviewed_at TEXT
            )
            """
        )
    )
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS idx_knowledge_candidates_status "
            "ON knowledge_candidates (status, created_at)"
        )
    )


async def _apply_0073_knowledge_candidates(conn) -> None:  # type: ignore[no-untyped-def]
    await ensure_knowledge_candidate_tables(conn)


async def _apply_0074_native_tables_retire(conn) -> None:  # type: ignore[no-untyped-def]
    """退掉 native provider 的两张专属表（2026-11-22）。

    native 实现已删除，`memory_scope_map` 与 `native_memory_suppressions`
    不再有任何读者；留着只会让人以为还有第二套记忆实现。0068 与 0070 仍
    留在计划里（库里有它们的记录），只把表删掉。
    """

    await conn.execute(text("DROP TABLE IF EXISTS memory_scope_map"))
    await conn.execute(text("DROP TABLE IF EXISTS native_memory_suppressions"))





async def _apply_0069_memory_scope_dims(conn) -> None:  # type: ignore[no-untyped-def]
    """十维作用域列：写入与判定读同一份标签（11.12）。"""

    for column, decl in (
        ("owner", "TEXT NOT NULL DEFAULT 'user'"),
        ("subject", "TEXT NOT NULL DEFAULT 'user'"),
        ("audience_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("context", "TEXT NOT NULL DEFAULT 'private'"),
        ("relation", "TEXT NOT NULL DEFAULT 'familiar'"),
        ("sensitivity", "TEXT NOT NULL DEFAULT 'normal'"),
        ("inference", "TEXT NOT NULL DEFAULT 'direct'"),
        ("retention", "TEXT NOT NULL DEFAULT 'long'"),
        ("role", "TEXT NOT NULL DEFAULT 'friend'"),
        ("device", "TEXT NOT NULL DEFAULT 'desktop'"),
    ):
        await _ensure_column(conn, "memory_scope_map", column, decl)

async def _apply_0051_assertion_revision(conn) -> None:  # type: ignore[no-untyped-def]
    """Per-fact revision so a cached vector can be judged against its source (11.4).

    ADR §5.2 step 2 promises "只有来源 revision 仍有效才保存缓存与排队索引操作",
    and §5.1 promises ``Hit`` carries ``source_revision``. Neither was checkable:
    ``embedding_cache.source_revision`` was written as a literal 0 by every
    production writer, and ``assertions`` had no revision at all. A stale vector
    therefore looked exactly like a fresh one, and ``rebuild_index`` could only
    compare record counts -- which pass while a row carries a vector produced
    from a superseded reading of the same fact.

    ``DEFAULT 0`` is meaningful rather than a placeholder. Every pre-migration
    row is 0 on both sides, so upgrading does not mark the whole existing cache
    stale and needs no backfill; any write after this migration bumps to >= 1,
    which is exactly what makes the old vector detectably behind.
    """

    await _ensure_column(conn, "assertions", "revision", "INTEGER NOT NULL DEFAULT 0")


async def _apply_0052_capability_schema_fingerprint(conn) -> None:  # type: ignore[no-untyped-def]
    """Record the tool contract a capability was verified against (§10).

    ``capability-skill-growth-v1`` §10 names "工具 schema 变化" as a condition
    that must push a skill to degraded/suspended, and §4 pins
    ``capability_manifest_hash`` into every expanded step. Neither was
    checkable: ``capabilities`` carried a hand-written ``version`` string that
    nothing compared against the live tool declaration, so a tool whose
    parameters changed kept its old competence verdict and continued to be
    claimable as if the contract still held.

    ``NULL`` is meaningful rather than a placeholder, for the same reason
    ``0051``'s ``DEFAULT 0`` was. Every pre-migration row is NULL, which
    :func:`sora.capability.skills.capability_drift` reads as "no fingerprint
    was ever recorded", NOT as drift. Backfilling a live hash here would
    retroactively bless capabilities that were never actually verified against
    today's schema -- the flattering reading, and the one the column exists to
    prevent. Detection becomes live per capability the next time one is
    registered or verified.
    """

    await _ensure_column(conn, "capabilities", "parameters_fingerprint", "TEXT")


async def _apply_0053_skill_body_fingerprint(conn) -> None:  # type: ignore[no-untyped-def]
    """Record the skill *steps* a capability's competence was earned against (§10).

    §4's ``capability_manifest_hash`` covers the tool contract; ``0052`` made the
    tool-schema half checkable. But §10 also says "技能版本和历史 outcome 保留，
    **不能静默用新步骤覆盖旧能力**", and nothing recorded which *steps* an
    accumulated verdict belonged to. ``SkillFileStore.write`` replaces
    ``SKILL.md`` in place and ``upsert_skill_capability`` left ``status`` and
    ``competence_profiles`` untouched on re-save, so re-learning the same
    ``skill_id`` with different steps carried the old confidence forward: she
    could claim an ability at 0.95 earned by steps that no longer existed.

    ``NULL`` means "no body fingerprint was ever recorded" and is treated as
    "cannot compare", never as a change -- the same argument ``0051`` and
    ``0052`` make. Every pre-migration row is NULL, so no existing capability is
    retroactively invalidated; detection starts on the next write.
    """

    await _ensure_column(conn, "capabilities", "body_fingerprint", "TEXT")


async def write_app_meta(engine: AsyncEngine, *, core_version: str, protocol_v: int) -> None:
    async with engine.begin() as conn:
        for key, value in (
            ("core_version", core_version),
            ("protocol_v", str(protocol_v)),
            ("created_at", _utc_now()),
        ):
            await conn.execute(
                text(
                    """
                    INSERT INTO app_meta (key, value) VALUES (:key, :value)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    WHERE key != 'created_at'
                    """
                ),
                {"key": key, "value": value},
            )


async def health_probe(engine: AsyncEngine) -> bool:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            row = (await conn.execute(text("SELECT COUNT(*) FROM schema_migrations"))).scalar_one()
            return int(row) >= 1
    except Exception:
        # False 会出现在 /health 与升级演练的读数里：只说「不健康」而不说为什么，
        # 拿到的是一个没有线索的结论。
        logger.warning("health probe failed", exc_info=True)
        return False


async def maintain_database(engine: AsyncEngine) -> dict[str, int]:
    """WAL checkpoint and PRAGMA optimize (retention spec section 8).

    The WAL grows with every write and is only folded back into the main
    database by a checkpoint, so without this the -wal file grows for the whole
    session. PRAGMA optimize lets SQLite refresh the statistics its planner
    uses, which keeps the hot-path indexes actually chosen as tables grow.

    Both are maintenance, not correctness: a failure here must not stop the
    application, so callers treat an exception as "maintenance skipped".
    """
    result: dict[str, int] = {"checkpointed_pages": 0, "optimize": 0, "skipped": 0}
    async with engine.connect() as conn:
        try:
            # A TRUNCATE checkpoint needs exclusive access. On a normal start
            # nothing else is writing and this is ~15 ms, but if another writer
            # does hold a transaction, the pooled 5000 ms busy timeout would stall
            # the caller for five seconds per statement (measured 11 s for the
            # pair). Maintenance is optional, so it gets a short budget and gives
            # up quickly instead of delaying startup. Measured worst case after
            # this change: 0.7 s, and 0.0 s when there is no contention.
            await conn.execute(text("PRAGMA busy_timeout=250"))
            for key, statement in (
                ("checkpointed_pages", "PRAGMA wal_checkpoint(TRUNCATE)"),
                ("optimize", "PRAGMA optimize"),
            ):
                try:
                    row = (await conn.execute(text(statement))).first()
                    if key == "checkpointed_pages":
                        result[key] = int(row[2] or 0) if row is not None else 0
                    else:
                        result[key] = 1
                except Exception:
                    result["skipped"] += 1
                    # 计数只说「跳过了一次」，不说跳的是哪条；维护是可选的，
                    # 但跳过的原因要能追。
                    logger.warning(
                        "database maintenance step skipped: %s", statement, exc_info=True
                    )
        finally:
            # busy_timeout is per connection; restore it before the connection
            # goes back to the pool so ordinary writes keep their 5 s budget.
            try:
                await conn.execute(text("PRAGMA busy_timeout=5000"))
            except Exception:
                pass
    return result


async def dispose_engine(engine: AsyncEngine) -> None:
    await engine.dispose()


def session_factory(engine: AsyncEngine) -> async_sessionmaker:
    return async_sessionmaker(engine, expire_on_commit=False)


def _split_statements(sql: str) -> list[str]:
    """Split a migration script on statement-boundary semicolons.

    分号只在**语句边界**切分；出现在以下位置的分号不是边界：

    - 字符串字面量（``'...'`` / ``"..."``，含 SQL 的 ``''`` 转义）——含
      ``';'`` 的 DEFAULT 字面量不再被切坏；
    - 注释（``--`` 行注释、``/* */`` 块注释）；
    - CREATE TRIGGER 的 BEGIN...END 体——触发器体内的语句分隔分号属于
      触发器，只有跟随体结束后 END 的分号才结束语句（migration 0020 的
      触发器体为此曾被迫绕开本函数手工逐条执行）。体里的 CASE...END
      用嵌套层数区分：CASE 的 END 属于表达式，层数归零后的 END 才结束
      触发器体。

    语句按原顺序返回，去掉首尾空白，空片段丢弃。
    """
    statements: list[str] = []
    buf: list[str] = []
    tokens: list[str] = []
    # CREATE [TEMP|TEMPORARY] TRIGGER 之后为真；触发器体内的分号不切分，
    # 体结束后（END 之后）的第一个分号正常结束语句。
    in_trigger = False
    trigger_body_ended = False
    # 体 BEGIN 已出现：WHEN 子句里的 CASE...END 在 BEGIN 之前，不该参与
    # 体内分号的判定。
    body_started = False
    # 体里的 CASE...END 嵌套层数：每个 CASE 开一层，END 先闭 CASE；CASE
    # 层数归零后的 END 才结束触发器体。含 CASE 的脚本因此少切，不含 CASE
    # 的脚本切分点与旧行为逐字一致。
    case_depth = 0
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch.isspace():
            buf.append(ch)
            i += 1
            continue
        if ch.isalnum() or ch == "_":
            start = i
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            word = sql[start:i]
            upper = word.upper()
            if upper == "TRIGGER" and _tokens_declare_trigger(tokens):
                in_trigger = True
            elif in_trigger and not body_started and upper == "BEGIN":
                body_started = True
            elif in_trigger and body_started and upper == "CASE":
                case_depth += 1
            elif in_trigger and body_started and upper == "END":
                if case_depth:
                    case_depth -= 1
                else:
                    trigger_body_ended = True
            elif in_trigger and trigger_body_ended:
                # END 之后还有词（畸形输入）：按触发器仍在继续处理。
                trigger_body_ended = False
            buf.append(word)
            tokens.append(upper)
            continue
        if ch == "'" or ch == '"':
            quote = ch
            start = i
            i += 1
            while i < n:
                if sql[i] == quote:
                    # SQL 的引号转义是翻倍（''）；成对出现时字面量未结束。
                    if i + 1 < n and sql[i + 1] == quote:
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            buf.append(sql[start:i])
            continue
        if ch == "-" and sql[i : i + 2] == "--":
            end = sql.find("\n", i)
            end = n if end == -1 else end
            buf.append(sql[i:end])
            i = end
            continue
        if ch == "/" and sql[i : i + 2] == "/*":
            end = sql.find("*/", i + 2)
            if end == -1:
                # 未闭合的块注释是损坏的脚本：静默吞掉会把后续语句
                # 一起吞进注释里，报错定位在几条语句之外。
                raise ValueError("unterminated block comment in migration script")
            buf.append(sql[i : end + 2])
            i = end + 2
            continue
        if ch == ";":
            if in_trigger and not trigger_body_ended:
                # 触发器体内的分号：属于触发器，不是语句边界。
                buf.append(ch)
                i += 1
                continue
            statement = "".join(buf).strip()
            if statement:
                statements.append(statement)
            buf = []
            tokens = []
            in_trigger = False
            trigger_body_ended = False
            body_started = False
            case_depth = 0
            i += 1
            continue
        buf.append(ch)
        # 其他标点（括号、点、逗号…）不清空 tokens：`CREATE /* comment */`
        # 或 `CREATE TEMPORARY TRIGGER` 的词序要活着走到 TRIGGER 的判定；
        # 只有语句分隔分号（上面那个分支）才重置。
        i += 1
        continue
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _tokens_declare_trigger(tokens: list[str]) -> bool:
    """CREATE [TEMP|TEMPORARY] TRIGGER 的词序判定。

    在当前词（TRIGGER）入列**之前**调用：tokens 的最后一个词是 TRIGGER
    的前一个词。CREATE 情形 len≥1，TEMP/TEMPORARY 情形 len≥2。
    """

    if len(tokens) >= 1 and tokens[-1] == "CREATE":
        return True
    if len(tokens) >= 2 and tokens[-2] == "CREATE" and tokens[-1] in {"TEMP", "TEMPORARY"}:
        return True
    return False


def _utc_now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()
