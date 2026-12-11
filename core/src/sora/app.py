from __future__ import annotations

import asyncio
import logging
import os
import time
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import uvicorn
from sqlalchemy.ext.asyncio import AsyncEngine

from sora import __version__
from sora.application.activity import ActivityStore
from sora.application.activity_autonomy import run_autonomous_step
from sora.application.activity_budget import ActivityBudgetStore
from sora.application.activity_execution import ActivityStepService, StepCoordinator
from sora.application.activity_model_step import (
    READING_KIND,
    STORY_KIND,
    ControlledCallPolicy,
    ModelStepExecutor,
)
from sora.application.audience_speaker import AudienceSpeaker, audience_policy_from_env
from sora.application.autonomy_config import AutonomyConfigStore, heartbeat_should_run
from sora.application.broadcast_alerts import BroadcastAlerts
from sora.application.broadcast_sync import BroadcastSync
from sora.application.cadence import policy_from_env
from sora.application.capacity import CapacityStore
from sora.application.clock_recovery import ClockRecovery
from sora.application.conversation import ConversationStore
from sora.application.copresence import CoPresenceStore, JointAttentionStore, SharedActivityStore
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.application.life import GoalLifeStore, InitiativeStore
from sora.application.life_loop import (
    LifeLoop,
    run_agenda_sweep,
    run_care_offer_producer,
    run_goal_wait_producer,
    run_inner_share_producer,
    run_life_producers,
    run_memory_echo_producer,
    run_schedule_exception_producer,
    surface_new_candidates,
)
from sora.application.live_story import LiveStory
from sora.application.live_story_driver import LiveStoryDriver
from sora.application.onboarding import OnboardingService
from sora.application.perception import PerceptionLoop, perception_enabled
from sora.application.programme import ProgrammeRunner
from sora.application.pulse import PresencePulse
from sora.application.share_learning import ShareLearningService
from sora.application.song_driver import SongDriver
from sora.application.songbook import Songbook
from sora.application.topic_thread import TopicThread
from sora.application.vault_service import VaultService
from sora.capability.broadcast import ObsConfig, ObsController
from sora.capability.chess_agent import build_game_agent
from sora.capability.content_pack import (
    PACKS_DIRNAME,
    persona_registry_from_pack_selection,
    persona_registry_from_scan,
    scan_packs,
)
from sora.capability.desktop_actions import DesktopActionGate
from sora.capability.skills import SkillGrowthStore
from sora.capability.tools import ToolRuntime, ToolsetSpec, build_default_registry
from sora.cognition.care_identity import CareStore, IdentityEvolutionStore
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.episode import EpisodeStore
from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.prospective import ProspectiveStore
from sora.cognition.reflection import ReflectionStore, RetentionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.simulation import SimulationStore
from sora.cognition.step_outcome import make_step_success_observer
from sora.cognition.store import CognitionStore
from sora.cognition.world import AttentionStore, EntityRegistry, Metacognition
from sora.cognition.world_learning import WorldLearningStore
from sora.config import (
    PROTOCOL_V,
    AppPaths,
    autonomy_budget_limits,
    autonomy_enabled,
    autonomy_policy_from_env,
    inner_share_min_age_hours,
    provider_env_file_settings,
    resolve_paths,
    sealed_boot_enabled,
)
from sora.continuity.lineage import LineageRegistry
from sora.continuity.migration import prepare_migration, verify_migration_package
from sora.continuity.vault import Vault, VaultState
from sora.gateway import GatewayConfig, LocalChannelGateway
from sora.gateway.adapters.desktop_executor import (
    DesktopExecutorAdapter,
    DesktopExecutorConfig,
)
from sora.gateway.adapters.link_peer import LinkBridge, LinkConfig
from sora.gateway.config import OneBotConfig
from sora.gateway.viewers import (
    ViewerRegistry,
    audience_memory_enabled,
    returning_pairs,
)
from sora.health import HealthBoard
from sora.inner.culture import SharedCultureStore
from sora.inner.inner_life import InnerLifeStore
from sora.ipc import CoreContext, generate_token
from sora.ipc.server import CoreContextHolder, create_ipc_app_over
from sora.memory.jobs import JobScheduler
from sora.memory.runtime import build_memory_provider
from sora.memory.world_sync import sync_world_claims
from sora.persona.assembly import DEFAULT_PROFILE_ID
from sora.persona.registry import DEFAULT_PERSONA_PROFILE_REGISTRY
from sora.ports.clock import SystemClock
from sora.ports.decision import build_decision
from sora.ports.desktop import ChannelDesktopPort, DisabledDesktopPort
from sora.ports.embedding import build_embedding, close_embedding
from sora.ports.model import build_model
from sora.ports.model_profiles import active_profile_id
from sora.ports.singing import build_singing_synthesizer
from sora.ports.status import resolve_provider_status
from sora.ports.vision import DisabledVision
from sora.ports.voice import (
    close_voice_adapters,
    list_voice_profiles,
    voice_profile_from_env,
)
from sora.presence.agenda import AgendaStore
from sora.presence.clock_watch import ClockWatch
from sora.presence.companion_life import CompanionLifeStore
from sora.presence.curiosity import CuriosityStore
from sora.presence.curiosity_producer import CuriosityProducer
from sora.presence.curiosity_sweep import CuriositySweepRunner
from sora.presence.energy import EnergyStore
from sora.presence.group_chatter import GroupChatter
from sora.presence.life_day import LifeDayStore
from sora.presence.needs import NeedsStore
from sora.presence.rhythm import UserRhythm, consolidation_due
from sora.presence.screen import ScreenPresenceStore
from sora.presence.temporal import TemporalRitualStore
from sora.presence.user_presence import UserPresenceStore
from sora.runtime.runs import RunController
from sora.runtime.turn_diagnostics import TurnDiagnosticsWindow
from sora.runtime.turn_observation import DEFAULT_TURN_OBSERVATIONS
from sora.store import (
    DatabaseKeyRejectedError,
    EncryptedDatabaseWithoutKeyError,
    PlaintextDatabaseWithKeyError,
    SchemaTooNewError,
    apply_migrations,
    create_engine,
    dispose_engine,
    health_probe,
    maintain_database,
    write_app_meta,
)
from sora.store.backup import (
    apply_pending_conversion,
    apply_pending_restore,
    create_backup,
    list_backups,
    open_backup_read_only,
    stage_conversion,
    stage_restore,
    verify_backup,
)


class _UtteranceAssetSink:
    """Narrow sink for utterance bytes (RunController consumes this shape)."""

    def __init__(self, paths: Any, engine: Any, vault: Any) -> None:
        self._paths = paths
        self._engine = engine
        self._vault = vault
        self._store = None

    def _local(self) -> Any:
        from sora.store.objects import LocalObjectStore

        if self._store is None:
            self._store = LocalObjectStore(self._paths, self._engine, self._vault)
        return self._store

    async def maintain(self) -> dict[str, int]:
        """启动收尾：修上次没提交的落仓，再回收没有活跃引用的资产。"""

        store = self._local()
        staging = store.sweep_staging()
        recovered = await store.recover_stale_operations()
        collected = await store.try_collect_garbage()
        return {
            "staging": len(staging),
            "recovered": len(recovered),
            "collected": len(collected),
        }

    async def store(self, data: bytes, *, media_type: str) -> dict | None:
        return await self._put(data, media_type=media_type, purpose="utterance")

    async def store_attachment(self, data: bytes, *, media_type: str) -> dict | None:
        """入站附件字节（网关 `POST /v1/assets` 用同一套对象仓与引用记录）。"""

        return await self._put(data, media_type=media_type, purpose="inbound_attachment")

    async def store_song(
        self, data: bytes, *, media_type: str, song_id: str
    ) -> dict | None:
        """整曲歌声字节的归档（G4）：引用以歌曲为名登记。

        与话语字节同一套对象仓与加密；所有者登记为 song，引用簿记与
        按引用回收由此指向正确的主人。
        """

        return await self._put(
            data,
            media_type=media_type,
            purpose="song_render",
            owner_type="song",
            owner_id=song_id,
        )

    async def _put(
        self,
        data: bytes,
        *,
        media_type: str,
        purpose: str,
        owner_type: str = "message",
        owner_id: str = "utterance",
    ) -> dict | None:
        from sora.store.objects import ObjectStoreError

        try:
            ref = await self._local().put_bytes(
                data,
                media_type=media_type,
                owner_type=owner_type,
                owner_id=owner_id,
                purpose=purpose,
            )
        except ObjectStoreError:
            return None
        return {
            "asset_id": ref.asset_id,
            "object_key": ref.object_key,
            "media_type": ref.media_type,
        }

    def read(self, object_key: str) -> bytes:
        """取回一段字节（`asset.get` 用）。

        与 `store` 不同，读失败**就地抛出**：一条历史语音打不开时，
        调用方需要知道是哪一步坏了，而不是拿到一段空音频。
        """

        return self._local().open_bytes(object_key)

    def size_of(self, object_key: str) -> int:
        """这段对象的明文字节数（`asset.get` 在读取之前用它判上限）。

        没有这个方法时那道预检恒被跳过：一个 8 MiB 的对象会被整个读进内存、
        解密一次，之后才发现装不下。
        """

        return self._local().size_of(object_key)


_capability_catalog = None


# Work is load (needs-signal-slice §2 decay row): while she is in a work phase
# the cognitive-load signal drifts BELOW neutral during the decay, so a long
# workday reads as accumulated load instead of a recovering signal. The set is
# deliberately narrow -- `overtime` is still her work, while `off_duty`
# (weekend) and every override get the plain regression to neutral. `busy` does
# NOT count: it is a booked personal block, not her work schedule, and loading
# the signal for it would read a personal appointment as unpaid work.
WORKDAY_LOAD_PHASES: frozenset[str] = frozenset({"working", "overtime"})


def _workday_load_phase(phase: str) -> bool:
    """Is this derived life phase one where she is working (and so carrying load)?"""
    return phase in WORKDAY_LOAD_PHASES


async def _pump_forever(tick, *, interval_s: float) -> None:
    """Run a light presence loop forever; one failed tick never stops it."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            await tick()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the loop outlives any tick
            logger.warning("presence pump tick failed", exc_info=True)


def _realtime_factory():
    # None unless SORA_OMNI_REALTIME_* is fully configured (zero provider).
    # resolve_face consults the registry on EVERY call (no frozen adapter):
    # a realtime session owns a websocket, so each call must construct a
    # fresh one; selection re-derives from the same resolver the catalog
    # reports, keeping the diagnostic and the factory one fact.
    from sora.capability.faces.registry import resolve_face

    return resolve_face("call")


def _realtime_factory_with_tools(tools: Any):
    """会话工厂 + 工具声明（G2）。

    工具列表在每次建会话时按需要重新取：它随能力门与技能成长变化，会话却是
    一次性的。None 的工具运行时不声明任何工具，语音回合照旧只能说话。
    """

    def _factory():
        session = _realtime_factory()
        if session is None or tools is None:
            return session
        defs = tools.openai_tool_defs_sync()
        if not defs:
            return session
        return type(session)(session._settings, tool_defs=defs)

    return _factory


logger = logging.getLogger("sora")

# B4 R2: the per-request ceilings a background step runs under. Module-level so
# the numbers are one auditable place rather than scattered through assembly.
CONTROLLED_STEP_POLICY = ControlledCallPolicy()


def _live_database_is_encrypted(db_path: Path) -> bool:
    """Whether the database on disk is an encrypted file (11.6).

    A missing or zero-length file is NOT encrypted: there is nothing to decrypt and
    a fresh database is created in plaintext unless an explicit key asks otherwise.
    This mirrors the probes in ``create_engine`` and ``apply_pending_conversion`` so
    the three agree about the same file -- an earlier round was burned by two code
    paths disagreeing about a half-written file.
    """
    from sora.store.sqlcipher_driver import header_is_plaintext_sqlite

    if not db_path.exists() or db_path.stat().st_size == 0:
        return False
    return not header_is_plaintext_sqlite(db_path)


@dataclass(frozen=True, slots=True)
class StorePreflight:
    """What startup knows about the store BEFORE any engine exists (11.6).

    Slice S1 of the sealed-boot design
    (docs/compose/spec/privacy-vault-conversion-design-20261019.md): this is the
    decision, computed in one place and returned as data. It is deliberately NOT
    acted on yet -- ``open_store`` keeps today's behaviour (build the engine and
    let ``create_engine`` refuse when the key is missing), so the slice is a pure
    split and every existing caller is unaffected.

    S2 consumes ``sealed``: an install that needs a key, has none, and HAS a key
    path (the user can type a password) must wait for the unlock instead of
    refusing, and then run the staged conversion before the first engine is ever
    created. That ordering is the only way a privacy vault's staged conversion can
    land: with a live engine the file swap is unsafe (measured), and once the
    engine exists the plaintext/encrypted decision has already been made.
    """

    paths: AppPaths
    #: None when there is no vault file: like today, no vault is constructed
    #: implicitly (see test_open_store_does_not_create_a_vault_when_none_exists).
    vault: Vault | None
    vault_service: VaultService | None
    #: The database on disk is encrypted, or a conversion/restore is staged.
    needs_key_now: bool
    #: A page key is resolvable right now (vault unlocked, or SORA_DB_KEY).
    has_key_now: bool
    #: Some path to a key exists, so waiting is a door that can actually open.
    key_path_exists: bool
    #: Which predicate fired, for the log and for IPC ("database-is-encrypted"...).
    reason: str | None

    @property
    def sealed(self) -> bool:
        """Needs a key, has none, and could get one -> wait for the unlock."""
        return self.needs_key_now and not self.has_key_now and self.key_path_exists


async def preflight_store(
    *,
    data_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    log_dir: str | Path | None = None,
) -> StorePreflight:
    """Resolve paths, apply a pending restore, bring the vault up, then DECIDE.

    Builds no engine and assembles no store: after this returns, the database has
    not been opened. This is every step the old ``open_store`` ran before the
    engine, plus the sealed-boot predicate.
    """
    paths = resolve_paths(data_dir, cache_dir, log_dir).ensure()
    if data_dir:
        # An explicit --data-dir must also move the *config* channel, not just the
        # database. Provider settings (including the DPAPI-protected secret file)
        # are resolved from SORA_DATA_ROOT by code deep in ports/* that never sees
        # these paths, so without this the run reads the machine-level
        # `%LOCALAPPDATA%\Sora\config\provider-env.json` while believing it is
        # sandboxed: `--data-dir` and `SORA_DATA_ROOT` were not equivalent, and a
        # "zero Provider" isolated launch on a configured machine still reported
        # chat/embedding as configured (found while booting the frozen build).
        os.environ["SORA_DATA_ROOT"] = str(paths.root)

    # Replace Restore must complete before the engine opens (instance-continuity §4)
    pending = apply_pending_restore(paths)
    if pending is not None:
        if pending.get("deferred"):
            # Expected for a privacy vault, which is still sealed at this point:
            # the restore needs the page key, so it waits for unlock instead of
            # being recorded as a failure. Saying so keeps "nothing happened" from
            # looking like a broken feature.
            logger.warning(
                "pending restore deferred until the vault is unlocked: %s", pending
            )
        else:
            logger.warning("applied pending restore: %s", pending)

    # A staged plaintext -> encrypted conversion (11.6) also runs here, and for the
    # same reason: it REPLACES the database file, so it must happen before any
    # engine exists. Doing it in-process was measured to be unsafe -- with an idle
    # engine the swap succeeds and then that engine can never open the file again
    # ("file is not a database"), because create_engine decides plaintext-vs-
    # encrypted when it is built. Hence: stage now, apply on the next start.
    #
    # The vault is brought up HERE, before the engine, for the same "before any
    # engine exists" reason. Measured 2026-10-18: with the vault constructed later
    # (its previous position, in run_forever) an encrypted database could not be
    # opened at all -- not even with a convenience vault that unlocks itself via
    # DPAPI -- because the key simply did not exist yet. A machine holding the key
    # was locked out of its own data, and a staged conversion could never land
    # (its marker was re-deferred on every start).
    #
    # Exposure rule, in ONE place (immediately before the engine is built): the
    # vault's key stays exposed only while the live database is actually encrypted.
    # Exposing it for a plaintext database would trip PlaintextDatabaseWithKeyError
    # and refuse to start -- the bricking measured in §6.23. The resolver's own
    # contract already yields None when there is no key to give; this extends that
    # to "no key is USABLE here", which is the honest answer for a plaintext file.
    #
    # Measured 2026-10-18: a convenience vault DOES expose a key even on a plaintext
    # database, so this rule is load-bearing, not theoretical. An earlier version of
    # this change also withdrew the key BEFORE the conversion; that copy was
    # redundant (a mutation removing it alone survived), so it is gone -- one
    # authority, so removing it cannot silently leave the other one in charge.
    # Only when the vault file already exists: constructing one implicitly would
    # give every zero-vault install a vault and, with DPAPI, silently switch on a
    # key the exposure rules then have to reason about -- the contract
    # test_open_store_does_not_create_a_vault_when_none_exists pins.
    #
    # run_forever REUSES this pair instead of building its own: a second
    # VaultService re-registers the global page-key resolver
    # (``VaultService.__init__`` calls ``set_db_key_resolver``), which silently
    # undoes the exposure withdrawal finish_store applies for a plaintext
    # database. One vault, one service, one unlock, one authority.
    vault = None
    vault_service = None
    if paths.vault_path.exists():
        vault = Vault(paths.vault_path)
        vault_service = VaultService(vault, db_path=paths.db_path)
        await vault_service.startup_unlock()
    return _decide_store_preflight(paths, vault, vault_service)


def _decide_store_preflight(
    paths: AppPaths, vault: Vault | None, vault_service: VaultService | None
) -> StorePreflight:
    """The sealed-boot predicate, computed and returned WITHOUT being acted on.

    Slice S1: ``open_store`` keeps today's behaviour and lets ``create_engine``
    refuse when a key is missing. Keeping the decision as data (rather than
    branching on it here) is what makes the next slice reviewable: the callers
    that must change are the ones named in the design, not "every caller".
    """
    from sora.store.backup import PENDING_RESTORE_FILE, conversion_pending
    from sora.store.db import _db_key

    reasons: list[str] = []
    if _live_database_is_encrypted(paths.db_path):
        reasons.append("database-is-encrypted")
    if conversion_pending(paths):
        reasons.append("conversion-staged")
    if (paths.backups / PENDING_RESTORE_FILE).exists():
        reasons.append("restore-staged")

    status = vault_service.status() if vault_service is not None else None
    return StorePreflight(
        paths=paths,
        vault=vault,
        vault_service=vault_service,
        needs_key_now=bool(reasons),
        has_key_now=_db_key() is not None,
        # Three ways a key can still arrive: the explicit escape hatch, a privacy
        # vault the user can unlock by typing, or a convenience vault that really
        # did unlock (DPAPI usable). A convenience vault whose DPAPI blob cannot
        # be read has NO key path -- waiting would be a door that never opens, so
        # that case must keep the readable refusal.
        key_path_exists=bool(
            os.environ.get("SORA_DB_KEY")
            or (status is not None and status.mode == "privacy")
            or (status is not None and status.state == "unlocked")
        ),
        reason=",".join(reasons) or None,
    )


async def finish_store(pre: StorePreflight) -> tuple[AppPaths, AsyncEngine, list[str]]:
    """Apply the staged work, then build the engine (the old ``open_store`` tail)."""
    paths = pre.paths
    vault_service = pre.vault_service

    try:
        from sora.store.db import _db_key

        pending_conversion = apply_pending_conversion(paths, _db_key())
    except Exception as exc:  # noqa: BLE001 - a staged job must never block boot
        logger.error("pending conversion could not be applied: %s", exc)
        pending_conversion = None
    if pending_conversion is not None:
        if pending_conversion.get("deferred"):
            # No key yet (sealed privacy vault): the marker is kept, so this lands
            # on a later start once the vault is unlocked. Same rule as restore.
            logger.warning(
                "pending conversion deferred until a database key is available: %s",
                pending_conversion,
            )
        else:
            logger.warning("applied pending conversion: %s", pending_conversion)

    # The single exposure authority, immediately before the engine is built. A
    # failed or deferred conversion leaves a PLAINTEXT file: exposing the key then
    # would turn a recoverable non-conversion into a refusal to start, so it is
    # withdrawn. Measured: a convenience vault DOES hand out a key for a plaintext
    # database, so without this the common "vault created, database still plaintext"
    # install would refuse to start -- the §6.23 bricking.
    if vault_service is not None and not _live_database_is_encrypted(paths.db_path):
        from sora.store.db import set_db_key_resolver

        set_db_key_resolver(None)

    try:
        engine = await create_engine(paths.db_path)
    except PlaintextDatabaseWithKeyError:
        # 11.6: a page key is configured but this database is unencrypted.
        # A bare traceback buries the one sentence that tells the user what to
        # do (measured: 26 lines of stack with the explanation last), and the
        # remedy -- unset the key -- is the opposite of what the documented
        # override suggested.
        #
        # Exit WITHOUT a traceback. Measured 2026-10-18: the shell never sees the
        # log -- the Rust supervisor reports only the last 12 lines of output, and
        # a re-raise put 10 of those 12 in front of the sentence. This condition is
        # fully understood and the sentence is the whole story, so the clean exit is
        # what the operator should read. The process still exits nonzero.
        logger.error(
            "refusing to start: a page key is configured but %s is not an "
            "encrypted database. SQLCipher cannot read a plaintext file, and "
            "encrypting an existing database is a conversion, not a setting. "
            "Nothing was modified. Unset SORA_DB_KEY (or clear the vault) to "
            "keep using this data.",
            paths.db_path.name,
        )
        raise SystemExit(1) from None
    except EncryptedDatabaseWithoutKeyError:
        # 11.6, the mirror image of the case above: the database on disk IS
        # encrypted but no page key is available yet. Measured 2026-10-18: this is
        # what a converted install looks like when it restarts, and the raw failure
        # was `file is not a database` after 26 lines of stack -- naming neither the
        # cause nor the fix, for a user whose vault is fine. The vault is built later
        # in startup (open_store returns before it), so this is a structural ordering
        # condition, not a corrupted file.
        #
        # Exit WITHOUT a traceback, unlike the sibling case above which re-raises.
        # Measured: the shell never sees the log -- the Rust supervisor reports only
        # the last 12 lines of output, and a re-raise puts eleven stack frames in
        # front of the explanation, so the operator-facing error banner is mostly
        # frames. This condition is fully understood and the sentence is the whole
        # story, so a clean single-line exit is what the user should read.
        logger.error(
            "refusing to start: %s is encrypted but no page key is available at "
            "this point in startup. This is a known ordering limitation, not a "
            "damaged file -- the engine is built before the vault is loaded, so the "
            "key cannot exist yet for either vault mode (a convenience vault "
            "unlocking without a password does not help here). Nothing was modified.",
            paths.db_path.name,
        )
        raise SystemExit(1) from None
    except DatabaseKeyRejectedError:
        # U9 (measured by probe_key_source_conflict.py): a key IS configured, the
        # file IS encrypted, and that key does not open it. Two sources can supply
        # a page key and the vault one silently wins over SORA_DB_KEY, so "wrong
        # key" here often means "the other source was used when this file was
        # written", not "the user typed something wrong". The raw shape was 36
        # stack frames ending in `file is not a database`, which names neither the
        # cause nor either key source. Exit WITHOUT a traceback for the same
        # measured reason as the two refusals above: the shell only sees the last
        # 12 lines, so the sentence has to BE the window.
        logger.error(
            "refusing to start: %s is an encrypted database and the page key that "
            "is configured does not open it. Either this is not the key the file "
            "was encrypted with -- the open vault and SORA_DB_KEY can both supply "
            "one, and the vault key wins when both are set -- or page 1 is damaged. "
            "Nothing was modified. Start with the key this database was encrypted "
            "with (unset SORA_DB_KEY, or clear the vault), or restore a backup.",
            paths.db_path.name,
        )
        raise SystemExit(1) from None
    try:
        applied = await apply_migrations(engine)
    except SchemaTooNewError as exc:
        # 11.10 旧二进制拒写新库. The refusal is the point; a bare traceback is
        # not. Say what is new, what this build knows, and that nothing was
        # written -- an operator reading the log must be able to act on it
        # without re-deriving the state from the schema.
        #
        # Exit WITHOUT a traceback, for a measured reason: the shell sees only the
        # last 12 lines of output, and a re-raise left 9 of them as stack frames
        # with this sentence ENTIRELY outside the window -- so the reassurance that
        # nothing was written never reached the user, on the one failure where
        # "your data is intact" is the thing they most need to know.
        logger.error(
            "refusing to open a database from a later schema generation: %s "
            "(this build knows up to %s; unrecognised: %s). Nothing was written.",
            exc.db_generation,
            exc.binary_generation,
            ", ".join(exc.unknown) or "(none named)",
        )
        raise SystemExit(1) from None
    await write_app_meta(engine, core_version=__version__, protocol_v=PROTOCOL_V)
    return paths, engine, applied


async def open_store(
    *,
    data_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    log_dir: str | Path | None = None,
) -> tuple[AppPaths, AsyncEngine, list[str]]:
    """The unchanged three-tuple contract: preflight, then finish.

    Kept so the non-startup call sites (tests, perf and profile scripts) are
    untouched by the split. ``run_forever`` calls the two halves directly so it
    can reuse the vault the preflight already unlocked.
    """
    pre = await preflight_store(data_dir=data_dir, cache_dir=cache_dir, log_dir=log_dir)
    return await finish_store(pre)


@dataclass(frozen=True, slots=True)
class AssembledRuntime:
    """What run_forever needs once the store exists (see assemble_runtime).

    A bundle rather than the context alone because serving and the shutdown order
    need the pump targets: the heartbeat loop, the gateway and the embedding client
    are created during assembly and closed afterwards.
    """

    ctx: CoreContext
    runs: RunController
    life_loop: LifeLoop
    gateway: LocalChannelGateway
    embedding: Any | None
    provider_status: dict[str, str]
    life_snapshot_tick: Any
    presence_pulse: Any
    audience_speaker: Any
    memory_tick: Any
    share_learning: ShareLearningService


async def assemble_runtime(
    pre: StorePreflight,
    paths: AppPaths,
    engine: AsyncEngine,
    applied: list[str],
    auth_token: str,
    *,
    enable_sqlite_vec: bool,
) -> AssembledRuntime:
    """Build every store, model and service, and return the wired context.

    This is the body of the old run_forever from the engine onwards. It is a
    separate function because the sealed-boot path (a privacy vault has no key at
    startup) must be able to call it AFTER an unlock, without a second copy of this
    wiring -- docs/compose/spec/privacy-vault-conversion-design-20261019.md.
    """

    # Bind port=0 and announce the real port only after uvicorn owns the socket.
    sqlite_vec_status: str | None = None
    from sora.store.vector import ensure_vec, is_enabled_from_env

    if enable_sqlite_vec or is_enabled_from_env():
        ok, version = await ensure_vec(engine)
        sqlite_vec_status = f"enabled:{version}" if ok else "unavailable"
    else:
        sqlite_vec_status = "disabled"

    async def _health() -> bool:
        return await health_probe(engine)

    provider_status = resolve_provider_status()
    # 11.6: the vault was built and auto-unlocked in the preflight (convenience via
    # DPAPI; privacy stays sealed until the user supplies the password; a failed
    # unlock is recorded and the vault left byte-identical — never an empty-db
    # overwrite). REUSE that pair instead of building a second one: a second
    # VaultService re-registers the global page-key resolver, undoing the exposure
    # withdrawal finish_store just applied for a plaintext database. One vault, one
    # service, one unlock.
    vault_service = pre.vault_service
    if vault_service is None:
        # No vault file. The same shape as before: a service still exists so
        # vault.status can answer exists=False, and nothing can have been
        # unlocked here, so there is no second unlock and no resolver to
        # re-register.
        vault = Vault(paths.vault_path)
        vault_service = VaultService(vault, db_path=paths.db_path)
        vault_status = await vault_service.startup_unlock()
    else:
        vault = pre.vault
        vault_status = vault_service.status()
    if vault_status.exists and vault_status.state != "unlocked":
        logger.warning(
            "vault sealed at startup (mode=%s, error=%s)",
            vault_status.mode,
            vault_status.last_error,
        )
    onboarding = OnboardingService(
        engine=engine,
        paths=paths,
        vault=vault,
        sqlite_vec=sqlite_vec_status,
        providers=provider_status,
    )
    await onboarding.ensure_schema()

    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    recovered = await conversations.recover_incomplete_after_restart()
    if any(recovered.values()):
        logger.warning("restart recovery: %s", recovered)
    model_profile = active_profile_id()
    # Assembly routes through the face registry (model-face-routing §4.1):
    # selection, configuration and construction share the resolvers the
    # catalog also reports, so "what the diagnostics say routes" and "what
    # runs" are one fact. Delegation guards:
    # - speaker: profiles NOT registered as faces (pydantic-ai-test) keep
    #   their legacy build_model path -- an unregistered profile must not
    #   silently fall to offline through the registry.
    # - voice_out/perceive: a zero face means the zero-provider default
    #   (disabled synthesizer/recognizer), exactly what the old builders
    #   returned unconfigured.
    from sora.capability.assembly import assemble_catalog as _assemble
    from sora.capability.faces.registry import resolve_face

    # Assembly happens here (once); the ctx wiring below reuses this catalog.
    _capability_catalog = _assemble()
    delegated_speaker: str | None = None
    if model_profile == "pydantic-ai-test":
        # Unregistered profile: legacy builder owns the speaker, and the
        # frozen snapshot must say SO instead of quoting the registry's
        # offline fallback -- a diagnostic that names a face the runtime
        # did not build is the D1 lie wearing a new coat.
        model = build_model(model_profile)
        delegated_speaker = f"legacy:{model_profile}"
    else:
        model = resolve_face("speaker")
        if model is None:  # pragma: no cover - offline face always available
            model = build_model(model_profile)
    embedding = build_embedding() if provider_status["embedding"] == "configured" else None
    # System One decision model (zero-provider default: rules carry everything).
    decision = build_decision()
    cognition = CognitionStore(engine)
    entities = EntityRegistry(engine)
    attention = AttentionStore(engine)
    metacog = Metacognition(engine)
    activity = ActivityStore(engine)
    indexing = EmbeddingIndexStore(engine, cognition=cognition, embedding=embedding)
    await indexing.ensure_space()
    # The space row is inserted once, so a Core that started without a provider
    # would keep the placeholder dim=8 forever. Reconcile it before the first
    # turn so the stored metadata matches the configured gateway from boot.
    await indexing.reconcile_space_dim_at_startup()
    emotion = AppraisalEmotionStore(engine)
    relationship = SelfRelationshipStore(engine)
    episodes = EpisodeStore(engine)
    # One clock for every life path (B1): tests may inject a FakeClock, the
    # default assembly stays on the wall clock.
    clock = SystemClock()
    # B4 R2: budget is constructed unconditionally, but the *model* step
    # executors are registered only when a chat Provider is actually configured.
    # That is the whole zero-Provider rule in one condition: with no provider,
    # `steps` has no executor that can reach a network, so no budget question
    # ever arises. The local curation executor from R1 stays either way.
    budget = ActivityBudgetStore(engine, clock=clock)
    # F1 chat guard: the same ledger also accounts *user-driven* model turns,
    # but only when the chat model can actually reach a gateway — the offline
    # profile is local and free, and budgeting it would be noise on every
    # turn. Limits resolve env > provider config file > defaults at startup.
    from sora.config import chat_budget_limits as _chat_limits_resolver

    chat_budget = budget if model_profile != "offline-v1" else None
    chat_budget_limits = _chat_limits_resolver if chat_budget is not None else None
    # B4.3: one coordinator owns the order between "dispatch" and "withdraw
    # permission". Both the step runtime and the conversation runtime hold the
    # same instance, so a user turn and a step commit are serialized by one
    # epoch rather than by two independent flags that can disagree.
    step_coordinator = StepCoordinator()
    autonomy_config = AutonomyConfigStore(engine, clock=clock)
    env_policy = autonomy_policy_from_env()
    env_budget = autonomy_budget_limits()
    # R12: runtime decisions from previous sessions fold over the env base, so
    # a restart keeps the user's last word instead of re-deriving everything
    # from environment variables. An empty ledger leaves the env defaults
    # exactly as they were.
    effective_autonomy = await autonomy_config.effective(env_policy, env_budget)
    autonomy_budget = effective_autonomy.budget
    # 健康看板在步骤服务之前构造：steps 的成败上报从第一条 attempt 就要
    # 有地方去（进度看门，Super-agent 借题）。
    health = HealthBoard()
    steps = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        budget=budget,
        budget_limits=autonomy_budget,
        coordinator=step_coordinator,
        # 进度看门：步骤成败上报健康看板，诊断面由此区分「安静的停滞」
        # 与「连续失败的步骤」（Super-agent 借题，目标闭环架构 v3.2）。
        health=health,
    )
    if provider_status["chat"] == "configured":
        for kind in (STORY_KIND, READING_KIND):
            steps.register_executor(
                ModelStepExecutor(kind=kind, model=model, policy=CONTROLLED_STEP_POLICY)
            )
    # B4 R3: reconcile anything a previous process left in flight, before the
    # heartbeat or a client can observe it. This only classifies -- it never
    # resumes, because resuming means re-issuing a request whose billing outcome
    # nobody knows.
    recovered_steps = await steps.recover_interrupted()
    if recovered_steps["released"] or recovered_steps["interrupted"]:
        logger.info(
            "step recovery: %s released, %s interrupted",
            recovered_steps["released"],
            recovered_steps["interrupted"],
        )
    intentions = ProspectiveStore(engine, clock=clock)
    goals = GoalLifeStore(engine, clock=clock)
    initiatives = InitiativeStore(engine, clock=clock)
    joint_attention = JointAttentionStore(engine)
    shared_activity = SharedActivityStore(engine)
    copresence = CoPresenceStore(engine)
    temporal = TemporalRitualStore(engine, clock=clock)
    culture = SharedCultureStore(engine)
    inner = InnerLifeStore(engine)
    world = WorldLearningStore(engine)
    await world.ensure_schema()
    skills = SkillGrowthStore(engine)
    # H5 skill files: her operational knowledge lives under the data root,
    # one SKILL.md per skill (data, not code). Deleting a directory
    # deactivates the skill -- the file is the single fact source.
    from sora.capability.skill_files import SkillFileStore

    skill_store = SkillFileStore(paths.data / "skills")
    # B4: content packs are mounted read-only from their own directory, beside
    # skills and for the same reason -- the directory IS the installation. The
    # scan verifies each manifest and its resource digests, and a refused pack
    # is reported rather than silently skipped (a person seeing "my pack is
    # missing" deserves the reason).
    pack_scan = scan_packs(paths.data / PACKS_DIRNAME)
    # B4 closure: verified persona packs become selectable profiles. The
    # selection is an env request (same shape as SORA_MODEL_PROFILE); an
    # unknown id falls back to the shipped persona AND is reported via diag
    # -- silently ignoring it is how "I installed a persona and she sounds
    # the same" becomes unexplainable.
    # 合并从内置注册表开始：包人格是追加，默认人格永远在，选择才有回退对象。
    persona_registry = DEFAULT_PERSONA_PROFILE_REGISTRY
    persona_pack_profiles, persona_pack_failures = persona_registry_from_scan(pack_scan)
    pack_failures: list[tuple[str, str]] = list(persona_pack_failures)
    for pack_profile in persona_pack_profiles:
        try:
            persona_registry = persona_registry.register(pack_profile)
        except ValueError as exc:
            # 一个坏包不能把装配带崩（与 scan/转换层同一原则）：id 冲突进
            # failures 清单，诊断面照样能区分「没装」与「装了用不了」。
            logger.warning(
                "persona pack %s conflicts with an existing profile and is skipped: %s",
                pack_profile.id,
                exc,
            )
            pack_failures.append((pack_profile.id, str(exc)))
    persona_pack_failures = tuple(pack_failures)
    persona_selection = persona_registry_from_pack_selection(
        persona_registry,
        os.environ.get("SORA_PERSONA_PROFILE"),
        default_profile_id=DEFAULT_PROFILE_ID,
    )
    if persona_selection.fallback_reason is not None:
        logger.warning("persona selection fell back: %s", persona_selection.fallback_reason)
    simulation = SimulationStore(engine)
    reflection = ReflectionStore(engine)
    retention = RetentionStore(engine)
    # companion-life-slice §1: her own schedule/availability + interests.
    companion_life = CompanionLifeStore(engine)
    await companion_life.ensure_schema()
    # needs-signal-slice §1: eight regulation signals, seeded neutral.
    needs = NeedsStore(engine)
    await needs.ensure_schema()
    # her-day slice: the factual record of what she actually did today (a
    # finished step's artifact, a recorded schedule exception).
    life_day = LifeDayStore(engine)
    await life_day.ensure_schema()
    # P-203: 她想知道的事 (product spec §2) -- a queue of questions she has not asked
    # yet. Nothing is invented here: her own step path writes rows through the IPC door.
    curiosity = CuriosityStore(engine)
    await curiosity.ensure_schema()
    # P-204: the producer derives her questions from rows that already exist (a paused
    # goal, a missed ritual). No model and no invention: a template over a real row.
    curiosity_producer = CuriosityProducer(
        curiosity, goals=goals, rituals=temporal, clock=clock
    )
    # P-206: the sweep needs a "when". Throttled, and it can never fail the heartbeat.
    curiosity_sweep = CuriositySweepRunner(curiosity_producer, clock=clock)
    # her diary (audit G-09): one page per local day, written from rows that
    # already exist. The writer runs inside the heartbeat, so it is opt-in with
    # autonomy; with no provider (offline profile) it writes nothing at all.
    from sora.application.diary import DiaryStore, DiaryWriter

    diary_store = DiaryStore(engine)
    await diary_store.ensure_schema()
    diary_writer = DiaryWriter(
        diary_store,
        model,
        life_day=life_day,
        emotion=emotion,
        relationship=relationship,
        reflection=reflection,
    )
    # One diary generation at a time, and never on the tick (P-115).
    _diary_task: dict[str, bool] = {"running": False}
    # 生活快照泵的进程内记忆（seq/digest/induct_day）：定义在两个 tick 闭包
    # 之前——闭包在运行期才解析自由变量，把定义留在闭包后面是靠启动顺序
    # 恰好成立，不是靠结构。重启即清空，与「关机不推进」同一语义。
    _life_snapshot_pump: dict[str, Any] = {}
    # agenda-reminder (goals-life §7): the plan view over commitments she
    # already holds, plus the sweep that closes the ones that missed their
    # window. No table of its own -- it projects intentions and next steps.
    agenda = AgendaStore(engine, clock=clock)
    # energy-load (goals-life §8): the load read face. Also declares no table:
    # two of §8's four fields already have a home (companion_needs.rest and the
    # autonomy budget ledger), so this only projects them.
    energy = EnergyStore(engine, clock=clock)
    # retention §4/§13: what the machine is storing, how fast that grows, and
    # what a retention policy would shed. It only MEASURES (it never deletes
    # anything), and it needs the paths because the bytes live in files.
    capacity = CapacityStore(engine, paths)
    voice_profile = voice_profile_from_env()
    # voice_out/perceive route through the registry too (model-face-routing
    # §4.1): resolve_face returns the configured adapter or None, and None
    # means the same zero-provider default the old builders returned
    # (disabled synthesizer/recognizer) -- no behavioral change, one fact.
    from sora.ports.voice import DisabledRecognizer, DisabledSynthesizer

    synthesizer = resolve_face("voice_out")
    if synthesizer is None:
        synthesizer = DisabledSynthesizer()
    recognizer = resolve_face("perceive")
    if recognizer is None:
        recognizer = DisabledRecognizer()
    care = CareStore(engine)
    identity = IdentityEvolutionStore(engine)
    lineage = LineageRegistry(engine)
    await lineage.ensure()
    # Maintenance, not correctness: a failure must not stop Core from starting
    # (the same rule the WAL checkpoint follows). A database that cannot be
    # written to is exactly when somebody wants the app to come up and say
    # how full the disk is -- not to refuse to start.
    try:
        await retention.apply_retention()
    except Exception:
        logger.warning("retention pass skipped", exc_info=True)
    # Fold the WAL back into the main database once per start and refresh the
    # planner statistics the hot-path indexes depend on (retention spec §8).
    # Maintenance, not correctness: a failure must not stop Core from starting.
    try:
        await maintain_database(engine)
    except Exception:
        logger.warning("database maintenance skipped", exc_info=True)
    # temporal-rituals §5, the missed sweep (step 5). It runs BEFORE the clock
    # recovery below, and the order is load-bearing: the sweep judges
    # "overdue" in absolute time (UTC), so a timezone change cannot turn a
    # commitment the person still keeps into a missed one -- while the
    # re-anchor would step an overdue occurrence forward into the future and
    # the miss would never be recorded at all (§8 asks whether to continue).
    missed = await temporal.reconcile_missed()
    if missed:
        logger.warning("ritual occurrences marked missed: %s", len(missed))
    # temporal-rituals §5 steps 2 and 3: notice that the machine's clock or
    # timezone moved, and recompute what that made stale (the ritual chain, the
    # calendar). §13 lists "a timezone change is recorded as a long absence" as
    # a failure mode and §15 asks that switching timezone not make it look
    # like the user left: the gap below is measured in UTC, so it is not
    # inflated by the change -- that is arithmetic, not a correction.
    clock_watch = ClockWatch(engine, clock=clock)
    clock_recovery = ClockRecovery(
        watch=clock_watch,
        temporal=temporal,
        life_day=life_day,
        companion_life=companion_life,
        energy=energy,
    )
    try:
        clock_report = await clock_recovery.run(clock.now())
    except Exception:
        logger.warning("clock change recovery skipped", exc_info=True)
        clock_report = None
    if clock_report is not None and clock_report.changed:
        logger.warning(
            "the machine's clock moved: %s; re-anchored %d ritual occurrence(s), "
            "re-filed %d day row(s)",
            [c.get("kind") for c in clock_report.changes],
            len(clock_report.reanchored),
            clock_report.calendar_days_moved,
        )
    # A process that died mid-step left its attempt running for good, and a
    # step whose attempt is still live can never be retried. Mark those
    # interrupted (not succeeded: a cut-short step produced no result) so the
    # step is runnable again -- and so nothing claims she finished it.
    reclaimed = await steps.reclaim_interrupted_attempts()
    if reclaimed:
        logger.warning("interrupted attempts reclaimed from a previous run: %s", reclaimed)
    # temporal-rituals §5: the operational gap. The space between the last
    # session and this one is how long the app was not running -- and it is
    # the fact a reunion is built on (§6). Recorded BEFORE this session opens,
    # or the gap would be measured against ourselves.
    absence = await temporal.record_absence()
    if absence and absence["seconds"] > 0:
        logger.info("absence since the last session: %.0fs", absence["seconds"])
    await temporal.open_session()

    from sora.capability.faces.registry import selected_face_ids

    # Catalog was assembled earlier (speaker routing); reuse it. The
    # selection snapshot is frozen AFTER assembly discovered every face:
    # one fact about what routes this process, quoted by autonomy.status and
    # capabilities.list instead of each surface re-reading the environment.
    selected_faces = selected_face_ids()
    if delegated_speaker is not None:
        # The registry's offline fallback must not be reported as the speaker
        # when assembly delegated an unregistered profile to build_model.
        selected_faces["speaker"] = delegated_speaker
    # Screen presence (P-134): the window visibility heartbeats land here. The
    # handler answers them, the speaker reads the stretch, and nothing persists
    # it -- presence is a live signal, not a record about the person.
    presence = ScreenPresenceStore()
    # 学习式作息：从用户自己的交互时间戳学活跃相位（无表读取投影）。
    rhythm = UserRhythm(engine, clock=clock)
    # 手动在场：用户显式声明 available/busy/away（持久化）。
    user_presence = UserPresenceStore(engine)
    # Utterance-asset sink wrapping the object store (utterance-ledger §3):
    # sealed vault or store failure returns None -- the turn degrades to a
    # text-only ledger record, never fails. Built before ctx: `asset.get`
    # reads through the same object store.
    utterance_sink = _UtteranceAssetSink(paths, engine, vault)
    # 对象仓维护：修上次没走到元数据提交的落仓（那种字节没有资产行认领，回收
    # 永远看不见它），再回收没有活跃引用的资产。与数据库维护同一条纪律——
    # 失败只记警告，不影响启动。
    try:
        object_maintenance = await utterance_sink.maintain()
        if any(object_maintenance.values()):
            logger.info("object store maintenance: %s", object_maintenance)
    except Exception:
        logger.warning("object store maintenance skipped", exc_info=True)
    # 视觉端口（ports/vision.py）：未配置时返回 DisabledVision，带图片的回合
    # 会在提示里明说「你看不到内容」。零 Provider 默认下不建立任何连接。
    vision = resolve_face("see")
    if vision is None:
        vision = DisabledVision()
    vault_key = None
    if pre.vault is not None and pre.vault.state is VaultState.UNLOCKED:
        vault_key = pre.vault.object_dek
    memory_provider = build_memory_provider(
        "independent",
        db_path=paths.data / "memory-independent.db",
        embedding=embedding,
        vault_key=vault_key,
    )
    await memory_provider.open()
    ctx = CoreContext(
        token=auth_token,
        data_dir=str(paths.data),
        health_fn=_health,
        sqlite_vec=sqlite_vec_status,
        onboarding=onboarding,
        conversations=conversations,
        runs=None,
        tools=None,
        model_profile=model.profile_id,
        providers=provider_status,
        cognition=cognition,
        entities=entities,
        attention=attention,
        metacog=metacog,
        activity=activity,
        steps=steps,
        step_coordinator=step_coordinator,
        # B4: what the packs directory mounted, and what it refused. Passed at
        # construction (not late-bound) because the scan happens before ctx
        # exists -- there is nothing here that needs ctx to build.
        content_packs=pack_scan,
        # B4 收口：生效的人格与回退原因进 diag，「装了包但声音没变」可查。
        persona_selection=persona_selection,
        # 通过校验但转换失败的人格包：scan 把它们报成 installed，
        # 只有这份清单能区分「没装人格包」与「装了但用不了」。
        persona_pack_failures=persona_pack_failures,
        # The configuration actually in force, so `autonomy.status` reports the
        # running policy rather than re-reading the environment at request time.
        # R12: this is the folded effective config (env base + ledger), the one
        # object the heartbeat, the step service and the diagnostic all read.
        autonomy_policy=effective_autonomy.policy,
        autonomy_budget=autonomy_budget,
        # The ledger the caps above are measured against. Without it the shell's
        # background-budget read had no store to call and reported None.
        autonomy_ledger=budget,
        autonomy_config=autonomy_config,
        chat_budget=chat_budget,
        chat_budget_limits=chat_budget_limits,
        indexing=indexing,
        emotion=emotion,
        relationship=relationship,
        goals=goals,
        initiatives=initiatives,
        intentions=intentions,
        episodes=episodes,
        memory=memory_provider,
        vault_service=vault_service,
        joint_attention=joint_attention,
        shared_activity=shared_activity,
        copresence=copresence,
        temporal=temporal,
        culture=culture,
        inner=inner,
        world=world,
        skills=skills,
        # Same store the tool runtime uses: the IPC surface needs it to satisfy
        # §15's "用户 can view/disable/delete each skill", which had no command.
        skill_store=skill_store,
        simulation=simulation,
        reflection=reflection,
        retention=retention,
        synthesizer=synthesizer,
        companion_life=companion_life,
        needs=needs,
        agenda=agenda,
        energy=energy,
        # screen presence (P-134): answers presence.report.
        presence=presence,
        # 手动在场：answers user_presence.*。
        user_presence=user_presence,
        # 健康看板：diag.get 读取。
        health=health,
        # 对象仓读口：asset.get 用它把一段字节取回给壳。
        utterance_assets=utterance_sink,
        life_day=life_day,
        diary=diary_store,
        # P-244: the door behind `diary.write` -- the same writer the heartbeat uses.
        diary_writer=diary_writer,
        curiosity=curiosity,
        curiosity_producer=curiosity_producer,
        curiosity_sweep=curiosity_sweep,
        clock_watch=clock_watch,
        capacity=capacity,
        recognizer=recognizer,
        voice_profile=voice_profile,
        voice_profiles=list_voice_profiles(),
        realtime_factory=_realtime_factory,
        selected_faces=selected_faces,
        care=care,
        identity=identity,
        lineage=lineage,
        migration_fns={
            "prepare": lambda note="": prepare_migration(paths, lineage, note=note),
            "verify": lambda package_dir, token: verify_migration_package(package_dir, token),
        },
        backup_fns={
            "create": lambda: create_backup(paths),
            "list": lambda: list_backups(paths),
            "verify": lambda bid: verify_backup(paths, bid),
            "restore": lambda bid, confirm_overwrite=False: stage_restore(
                paths, bid, confirm_overwrite=confirm_overwrite
            ),
            "inspect": lambda bid: open_backup_read_only(paths, bid),
            # 11.6: queue the plaintext -> encrypted conversion for the NEXT start.
            # It cannot run now -- see VAULT_STAGE_CONVERSION's docstring -- so the
            # command only stages, and apply_pending_conversion performs it in
            # open_store() before the engine opens.
            "stage_conversion": lambda confirm: stage_conversion(
                paths, confirm_plaintext_expiry=confirm
            ),
        },
        paths=paths,
    )
    # B站分享学习：用户发来视频链接时登记任务，后台取字幕或转写、总结成
    # 世界知识，再在来源会话补一条摘要。没有配置对话模型时整条学习按跳过
    # 处理并记录原因，不会为了取数去连 B 站。
    share_learning = ShareLearningService(
        engine=engine,
        conversations=conversations,
        world=world,
        model=model,
        recognizer=recognizer,
        memory=memory_provider,
        emit=ctx.emit,
        cookie=(
            os.environ.get("SORA_BILIBILI_COOKIE", "")
            or provider_env_file_settings().get("SORA_BILIBILI_COOKIE", "")
        ),
    )
    # A step started by the heartbeat has no client waiting on the reply, so its
    # terminal states are broadcast or the shell never learns she did something.
    # Wired after construction because the context *is* the broadcaster.
    steps.set_emitter(ctx.emit)
    # C3.2: the same terminal state also becomes a *candidate* reflection. It is
    # provisional on purpose -- one finished step is a fact, not a trait, and it
    # stays out of the prompt until a person confirms it (see cognition.step_outcome).
    steps.set_success_observer(make_step_success_observer(engine, reflection))
    # skills gates capability-bound tool visibility (capability-skill-growth-v1:
    # Tool Runtime owns real availability; the model never self-reports it).
    # R5: 桌面动作的中枢。端口决定能不能真的动手；审计与幂等在门里，
    # 所以即使端口缺席，每一次尝试也留下痕迹。
    # G1：原生执行器通道。执行器是壳的一个进程，它主动连到 /desktop/ws；没有
    # 它的时候端口停在 DisabledDesktopPort，桌面动作整体不可见——与 Zero-Provider
    # 同一条纪律。通道一旦连上，available 变真，两个工具随第一次可见性刷新出现。
    desktop_executor_config = DesktopExecutorConfig.from_env()
    desktop_executor = (
        DesktopExecutorAdapter(desktop_executor_config)
        if desktop_executor_config.configured
        else None
    )
    ctx.desktop_gate = DesktopActionGate(
        ChannelDesktopPort(desktop_executor) if desktop_executor else DisabledDesktopPort(),
        clock=clock,
    )
    # 游戏代理（G1）：没有配引擎时给禁用实现，端口本身就拒绝——与零 Provider
    # 同一条纪律，不假装想出了一步。它只决定「动什么手」，动作仍然走动作门。
    game_agent = build_game_agent()
    # 画面感知（G1）：默认关。打开它才抓屏；没打开时这一项整体不存在，提示词里
    # 也不会多一行「没看到」的噪声。
    perception = (
        PerceptionLoop(ctx.desktop_gate, vision=vision, clock=clock)
        if perception_enabled()
        else None
    )
    # 每个进程一份自己的注册表：模块级的 DEFAULT_TOOL_REGISTRY 是引导用的
    # 只读清单，往它上面挂桌面动作、话题线与链接读取会让同进程里第二次装配
    # 看见上一次装配的工具面。
    tool_runtime = ToolRuntime(
        conversations,
        ctx.emit,
        data_dir=paths.data,
        skills=skills,
        skill_store=skill_store,
        memory=cognition,
        registry=build_default_registry(),
    )
    # 节奏档在这里就要定下来：工具面要按它决定哪些工具可见（话题线只在 stage
    # 下有意义）。它只读环境变量，没有外部依赖，提前到这里不改变任何时序。
    speaker_cadence = policy_from_env()
    # R7/G9: 节目单与话题线只在 stage 节奏下存在；companion 没有这两件事。
    programme = ProgrammeRunner(clock=clock) if speaker_cadence.name == "stage" else None
    topic_thread = TopicThread(clock=clock) if speaker_cadence.name == "stage" else None
    # R5b: 桌面动作进工具面。没有原生执行器时 check_fn 把两个工具整体隐藏，
    # 模型看不到一组永远失败的动作；端口接上之后它们自动出现并要求批准。
    from sora.capability.desktop_actions import desktop_tool_specs as _desktop_specs

    tool_runtime.registry.register_toolset(
        ToolsetSpec(
            name="desktop",
            description="操作桌面与看屏幕（需要批准）",
            tools=("desktop_act", "desktop_look"),
        )
    )
    for _spec in _desktop_specs(ctx.desktop_gate):
        tool_runtime.registry.register(_spec)
    # G2: 实时会话要声明工具，而工具运行时在上下文之后才建，所以工厂在这里补上。
    # 语音回合与文本回合共用同一份工具面与同一条批准链。
    ctx._realtime_factory = _realtime_factory_with_tools(tool_runtime)
    # G9: 话题线的写入面。陪伴节奏下整体隐藏：没有「这一段在讲什么」这回事。
    from sora.capability.topic_tool import topic_tool_specs as _topic_specs

    tool_runtime.registry.register_toolset(
        ToolsetSpec(
            name="topic",
            description="记下这一段在讲什么（直播节奏）",
            tools=("topic_note",),
        )
    )
    for _spec in _topic_specs(
        topic_thread, enabled=speaker_cadence.name == "stage" and topic_thread is not None
    ):
        tool_runtime.registry.register(_spec)

    # 链接读取：回合内读 B 站视频的标题、简介、官方 AI 摘要、字幕与画面描述。
    # 自动执行、不需要批准，因为它只读取数；QQ 版面没有批准入口，需要批准的
    # 工具在那里只会让回合停在半句话上。优先走用户机器上的 bili CLI（有画面），
    # 没有这个可执行文件时退回公开接口（只有字幕）。
    from sora.application.bili_cli import BiliCliVideoSource as _BiliCliVideoSource
    from sora.capability.link_reader import link_reader_tool_specs as _link_specs

    bili_cli = _BiliCliVideoSource()
    tool_runtime.registry.register_toolset(
        ToolsetSpec(
            name="link",
            description="读别人发来的链接内容",
            tools=("read_link",),
        )
    )
    for _spec in _link_specs(share_learning.source, cli=bili_cli, vision=vision):
        tool_runtime.registry.register(_spec)

    # Two-level capability registration (utterance-ledger plan §7-§8):
    # mount the tool domain now that its registry exists; face discovery
    # already happened before ctx construction.
    from sora.capability.assembly import mount_tool_domain

    # Pass the runtime, not just the registry: the capability gate is async and
    # lives on the runtime, so the catalog's count is only truthful when it can
    # read the published gate result (see _ToolRegistryAdapter).
    mount_tool_domain(_capability_catalog, tool_runtime.registry, tool_runtime)
    # Publish the gate reading before the first turn, so the settings/diagnostic
    # surface reports the model's real tool face from startup rather than an
    # empty "nothing hidden yet" that reads as "nothing is hidden".
    await tool_runtime.refresh_visibility()
    committer = CognitiveCommitter(engine)
    # Reply pacing (2026-10-15): in the product the hold is a tendency; the
    # e2e harness runs SORA_PACING=off so a night run behaves like a day run.
    from sora.presence.reply_pacing import ReplyPacing, text_window_s

    reply_pacing = ReplyPacing.from_env()
    logger.info(
        "reply pacing holds=%s peek_busy=%s dawdle=%s",
        reply_pacing.holds,
        reply_pacing.peek_busy,
        reply_pacing.dawdle,
    )
    # 文字回合开窗（human-pacing §3.5，2026-11-17）：她空闲、收到纯文字时先停
    # 一小段，同会话随后到达的消息折进同一个回合一起答。默认 2.5 秒，设 0 关闭，
    # 非法值按关闭处理。开窗随网关启用而开——桌面壳的网关默认关，它不需要开窗。
    gateway_flag_on = os.environ.get("SORA_GATEWAY_ENABLED", "0").strip() == "1"
    text_window_s_value = text_window_s(gateway_enabled=gateway_flag_on)
    logger.info("text window s=%s", text_window_s_value)
    # She may open the conversation herself (the persona ruler's 主动消息库 ✓).
    # ONE speaker for every proactive entrance: the boot (maybe_speak), the
    # always-on presence pump (maybe_speak_on_tick), the candidate sources
    # (P-116/P-118) and the return greeting (P-120). Built BEFORE the controller
    # because a returning person is greeted inside the turn that brings them
    # back. The boot's own try-block still wraps the CALL, not the construction.
    speaker = InitiativeSpeaker(
        conversations,
        relationship,
        engine,
        clock=clock,
        # Candidate sources (P-116): a shared date or a due commitment can make
        # her speak first, not only the clock.
        agenda=agenda,
        temporal=temporal,
        # Her own recent reflections (P-118): a thought she recorded can make
        # her speak first.
        reflection=reflection,
        # Her own load (P-129): a day that used her up can make the sleepy line
        # true instead of just plausible.
        energy=energy,
        # The person's own words (P-130): a statement they made can bring her
        # back to it later, instead of only when they write again.
        emotion=emotion,
        # How long a window has been visible (P-134): the only honest source for
        # "you have been at this screen a while".
        presence=presence,
        # 学习式作息：用户的休息谷里自主 tick 不开口。
        rhythm=rhythm,
        # 约定跟进：承诺候选说出口后标记 followed_up。
        intentions=intentions,
        # 手动在场：用户声明在忙/离开时自主 tick 退让。
        user_presence=user_presence,
        # The optional rewrite (P-117). The speaker itself checks the profile:
        # offline never calls a provider; the literal corpus line is the fallback.
        model=model,
        # 节奏档（R3）：companion 是默认，stage 由 SORA_CADENCE 选择。两档共用
        # 同一份人格与抑制链，只换每日上限与冷却；未识别的值退回 companion。
        cadence=speaker_cadence,
        programme=programme,
    )
    runs = RunController(
        conversations,
        model,
        emit=ctx.emit,
        clock=clock,
        cognition=cognition,
        entities=entities,
        attention=attention,
        metacog=metacog,
        activity=activity,
        indexing=indexing,
        emotion=emotion,
        relationship=relationship,
        culture=culture,
        temporal=temporal,
        world=world,
        inner=inner,
        care=care,
        identity=identity,
        reflection=reflection,
        companion_life=companion_life,
        pacing=reply_pacing,
        text_window_s=text_window_s_value,
        needs=needs,
        energy=energy,
        life_day=life_day,
        # P-120: greet a person who just came back, before answering them.
        initiative_speaker=speaker,
        tools=tool_runtime,
        skill_store=skill_store,
        committer=committer,
        episodes=episodes,
        embedding=embedding,
        intentions=intentions,
        initiatives=initiatives,
        decision=decision,
        utterance_assets=utterance_sink,
        budget=chat_budget,
        chat_budget_limits=chat_budget_limits,
        step_coordinator=step_coordinator,
        persona_profile_id=persona_selection.selected.id,
        persona_registry=persona_registry,
        # 健康看板：模型流与索引补作业的结果报到同一块看板上。
        health=health,
        # 视觉端口：带图片的回合靠它把字节变成一句话。
        vision=vision,
        # 流式语音（live-presence R1）：Core 在文本边到边到达时切句合成，壳按
        # 帧播放。零 Provider 时必须传 None：传 DisabledSynthesizer 会让每一句都
        # 触发一次必然失败的合成，日志与开销都白花——「未配置就不连接」这条纪律
        # 在语音这里同样成立。
        synthesizer=(
            None if getattr(synthesizer, "profile_id", "disabled") == "disabled" else synthesizer
        ),
        # 节目单（G9）：stage 才有，提示词据此约束这一回合的输出形状。
        programme=programme,
        # 话题线（G9）：写入面是 topic_note 工具，读取面是提示词贡献者。
        topic_thread=topic_thread,
        # 画面感知（G1）：只有打开时才存在。
        perception=perception,
        memory=memory_provider,
        memory_inject=os.environ.get("SORA_MEMORY_INJECT") == "1",
        memory_write=True,
        share_learning=share_learning,
    )
    ctx.runs = runs
    # 高频决策循环（R3b）：只决定「什么时候去问一次」。内容、候选与抑制链
    # 仍然只有 speaker 一份，所以两档节奏不会长出第二套判断。
    async def _pulse_ready() -> dict[str, Any] | None:
        return await speaker.maybe_speak_on_tick(
            last_user_message_at=await conversations.last_user_message_at(),
            busy=runs.has_active_run(),
            emit=ctx.emit,
        )

    presence_pulse = PresencePulse(
        runs=runs, on_ready=_pulse_ready, policy=speaker_cadence, clock=clock
    )
    ctx.presence_pulse = presence_pulse
    ctx.programme = programme
    ctx.topic_thread = topic_thread
    ctx.perception = perception
    ctx.game_agent = game_agent
    # G7: 观众识别。默认关；关着时这张表一行都不写，读也是空的。
    viewers = ViewerRegistry(engine, enabled=audience_memory_enabled())
    await viewers.ensure_schema()
    ctx.viewers = viewers
    # G7: 直播情节。只在 stage 节奏下写：陪伴没有「一场直播」这个概念。
    live_story = LiveStory(episodes, cognition, enabled=speaker_cadence.name == "stage")
    ctx.live_story = live_story
    # G4: 曲库。只存歌词时间轴与伴奏的键；伴奏字节在对象仓。
    songbook = Songbook(engine)
    await songbook.ensure_schema()
    ctx.songbook = songbook
    # G4: 歌曲段驱动。只在有节目单（stage 节奏）时存在；歌声端口对任何
    # 档位都退回禁用实现，驱动在拒绝时安静经过，诊断面报原因。
    singing = build_singing_synthesizer()
    song_driver = (
        SongDriver(
            programme,
            songbook,
            singing,
            emit=ctx.emit,
            clock=clock,
            live_story=live_story,
            asset_sink=utterance_sink,
        )
        if programme is not None
        else None
    )
    ctx.song_driver = song_driver
    # G10: 联动说话者。默认关；连麦的每一句话经网关进来，走同一条回合链路。
    link_bridge = LinkBridge(LinkConfig.from_env())
    ctx.link_bridge = link_bridge
    # G5: 播出控制。没有配 obs-websocket 口令时这一项整体不存在——不连、不猜。
    obs_config = ObsConfig.from_env()
    obs_controller = ObsController(obs_config) if obs_config.configured else None
    if obs_controller is not None:
        # 建连放在这里：控制器建好之后不连，播出推进与警报的每一步都会读到
        # connected=False 并静默跳过，两片功能看起来在、实际从不工作。
        # OBS 没开是常态，连接失败只降级，不影响启动。
        connected = await obs_controller.connect()
        if not connected:
            logger.info("OBS configured but not reachable; broadcast stays idle")
    ctx.broadcast = obs_controller
    # G5: 播出推进。节目单与 OBS 之间唯一的连接点；只在 stage 且配了 OBS 时存在。
    broadcast_sync = (
        BroadcastSync(programme, obs_controller)
        if obs_controller is not None and programme is not None
        else None
    )
    ctx.broadcast_sync = broadcast_sync
    ctx.tools = tool_runtime
    # B3 follow-up: subscribe the first real consumer. Until now the observation
    # bus had ZERO subscribers in production -- a shape with no capability, and
    # the turn's own timing trace was computed every turn and thrown away
    # (_runtime_timing_sink is never injected). The window makes the last few
    # turns readable on the diagnostic page instead of only in runs.py.
    turn_diagnostics = TurnDiagnosticsWindow()
    turn_diagnostics.subscribe_to(DEFAULT_TURN_OBSERVATIONS)
    ctx.turn_diagnostics = turn_diagnostics
    ctx.committer = committer
    # P-244: the speaker is built after ctx (it needs the model profile and the
    # presence/energy stores), so the panel's silence report reaches it through a
    # post-construction write. Without this line the handler reads None and the
    # panel silently shows nothing -- the same defect the slice is closing,
    # reintroduced one layer up.
    ctx.initiative_speaker = speaker
    # Producer registry (architecture-evolution §A1): the two B3-era
    # producers migrate as the first entries; M4's remaining packages
    # (needs/agenda/ritual/energy) register alongside without touching the
    # heartbeat again. Declarative deps: ``requires`` names ctx attributes,
    # resolved and presence-checked by the registry each tick -- an absent
    # store skips the producer loudly in the log instead of Nones sliding
    # through closures. The care producer's stage gate stays INSIDE the
    # handler (it reads the relationship store asynchronously);
    # enabled_when is for synchronous gates only.
    async def _run_life(now, initiatives, intentions, activity):  # type: ignore[no-untyped-def]
        return await run_life_producers(
            now=now,
            initiatives=initiatives,
            intentions=intentions,
            activity=activity,
        )

    async def _run_care(now, initiatives, activity, relationship, needs):  # type: ignore[no-untyped-def]
        return await run_care_offer_producer(
            now=now,
            initiatives=initiatives,
            activity=activity,
            relationship=relationship,
            needs=needs,
        )

    # goals-life §7 (agenda-reminder): the sweep producer surfaces nothing --
    # it closes commitments that aged past the grace window. The reminder
    # producer above already announced them while they were still in window,
    # so this is expiry, not a second announcement of the same miss.
    async def _run_agenda(now, agenda):  # type: ignore[no-untyped-def]
        return await run_agenda_sweep(now=now, agenda=agenda)

    # goals-life §5: §5's goal selection had no caller at all -- goals could be
    # created, advanced, failed and completed, and nothing ever chose anything
    # because of one. This producer is that missing wire. It proposes ``wait``,
    # never ``act``: the executor accepts only NEXT_STEP_STALLED_KIND, so an
    # ``act`` candidate here would be refused at the gate -- the exact shape C3
    # left behind. Registered through the same registry, so the heartbeat still
    # names no producer.
    # She has something she wants to say (inner-life §6, the self-sharing half).
    # The candidate carries no text: only the id of the thought, so the line
    # itself still has to leave through the gate.
    async def _run_inner_share(now, initiatives, inner):  # type: ignore[no-untyped-def]
        return await run_inner_share_producer(
            now=now,
            initiatives=initiatives,
            inner=inner,
            # 6 h by default; the journeys pin it to 0 so they can reach the
            # accept path without waiting (P-143).
            min_age_hours=inner_share_min_age_hours(),
        )

    async def _run_goal_wait(now, goals, initiatives):  # type: ignore[no-untyped-def]
        # Only speaks when no other producer did this tick. §5's selection
        # decides what she would work on; it must not outrank a real stall or a
        # care offer that already said something.
        if _tick_state.get("others_proposed"):
            return ProducerReport()
        return await run_goal_wait_producer(now=now, goals=goals, initiatives=initiatives)

    # 主动回响（市场调研 §3.5）：很久以前开始、至今没有聊完的话题变成候选。
    # 纯数据库读加 propose，谱系随来源 evidence 退休。
    async def _run_memory_echo(now, initiatives, episodes):  # type: ignore[no-untyped-def]
        return await run_memory_echo_producer(
            now=now,
            initiatives=initiatives,
            episodes=episodes,
        )

    # life-schedule slice: her own schedule exception. A rest day on which she
    # still has unfinished companion-owned work becomes a recorded ``workday``
    # -- silent (no candidate), bounded to one decision per day by the override
    # it writes, and skipped entirely whenever any override is already set.
    async def _run_perception(now, perception):  # type: ignore[no-untyped-def]
        """画面感知（G1）的周期驱动。

        心跳比感知间隔密得多（60 秒一次 tick 对 2 秒一次抓取），所以这里按
        perception.interval_s 自己节流：到点才抓一帧。没到点返回空报告，心跳
        照常继续——一个没抓东西的 tick 不该在报告里留下痕迹。

        抓取失败只记在感知自己的计数里，不进候选：屏幕抓不到是能力问题，
        不是「她有事要说」。
        """
        if not perception.available:
            return ProducerReport()
        last = _perception_state.get("last_at")
        if last is not None and (now - last).total_seconds() < perception.interval_s:
            return ProducerReport()
        _perception_state["last_at"] = now
        await perception.capture_once()
        return ProducerReport()
    async def _run_schedule_exception(now, companion_life, activity):  # type: ignore[no-untyped-def]
        return await run_schedule_exception_producer(
            now=now,
            companion_life=companion_life,
            activity=activity,
        )

    # Per-tick scratch shared with _life_tick below: how many candidates the
    # other producers produced. A dict rather than a nonlocal because the
    # handler is built here and read in the tick loop.
    _tick_state: dict[str, int] = {"others_proposed": 0}
    #: 感知自己节流的时点。心跳密、抓取疏，节流状态放在 tick 之外。
    _perception_state: dict[str, datetime] = {}

    from sora.application.life_loop import ProducerReport
    from sora.application.producers import ProducerRegistry, ProducerSpec

    _producer_registry = ProducerRegistry()
    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="b3_due_and_stalled",
            handler=_run_life,
            requires=("initiatives", "intentions", "activity"),
        )
    )
    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="care_offer",
            handler=_run_care,
            requires=("initiatives", "activity", "relationship", "needs"),
        )
    )
    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="agenda_due",
            handler=_run_agenda,
            requires=("agenda",),
        )
    )
    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="goal_wait",
            handler=_run_goal_wait,
            requires=("goals", "initiatives"),
        )
    )
    # She has something she wants to say: the other half of inner-life §6
    # ("self-sharing"). The proposal carries NO text -- only the id of the
    # thought -- so the line itself still has to leave through the gate.
    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="inner_share",
            handler=_run_inner_share,
            requires=("initiatives", "inner"),
        )
    )
    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="memory_echo",
            handler=_run_memory_echo,
            requires=("initiatives", "episodes"),
        )
    )
    # G5 播出推进：副作用型生产者。节目单的分段变成 OBS 的场景，失败只让场景没切。
    async def _run_broadcast(now, broadcast_sync):  # type: ignore[no-untyped-def]
        result = await broadcast_sync.step(now=now)
        if result.get("reason") not in {"unchanged", "not_connected"}:
            logger.info("broadcast sync: %s", result.get("reason"))
        return ProducerReport()

    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="broadcast_scene",
            handler=_run_broadcast,
            requires=("broadcast_sync",),
        )
    )
    # G4 歌曲段：副作用型生产者。进入 song 段启动演出，离开即终止；
    # 合成拒绝安静经过，autonomy.status 的 song_driver 一节报原因。
    async def _run_song(now, song_driver):  # type: ignore[no-untyped-def]
        result = await song_driver.step(now=now)
        if result.get("reason") not in {"not_song", "already_attempted"}:
            logger.info("song driver: %s", result.get("reason"))
        return ProducerReport()

    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="song_performance",
            handler=_run_song,
            requires=("song_driver",),
        )
    )
    # 记忆维护：幂等作业调度器，衰减六小时、巩固一小时；不阻塞心跳。
    _memory_jobs = JobScheduler()

    async def _memory_decay_job(current: float) -> dict:
        report = await memory_provider.decay(
            datetime.fromtimestamp(current, UTC)
        )
        return {
            "archived": int(report.get("archived", 0)),
            "updated": int(report.get("updated", 0)),
        }

    async def _memory_consolidate_job(current: float) -> dict:
        report = await memory_provider.consolidate(
            "*", datetime.fromtimestamp(current, UTC)
        )
        return {
            "episodes_created": report.episodes_created,
            "items_updated": report.items_updated,
            "skipped": report.skipped,
        }

    async def _memory_maintain_job(current: float) -> dict:
        return await memory_provider.maintain(
            datetime.fromtimestamp(current, UTC)
        )

    async def _memory_world_job(current: float) -> dict:
        return {
            "world_claims": await sync_world_claims(
                memory_provider, await world.active_claims()
            ),
            "stale_candidates": await world.expire_stale_candidates(),
            "corroborated": len(await world.promote_corroborated_candidates()),
        }

    _memory_jobs.register("memory.decay", 21600, _memory_decay_job)
    _memory_jobs.register("memory.maintain", 3600, _memory_maintain_job)
    _memory_jobs.register("memory.world", 3600, _memory_world_job)
    _memory_jobs.register("memory.consolidate", 3600, _memory_consolidate_job)

    async def _run_memory(now, memory):  # type: ignore[no-untyped-def]
        current = now.timestamp() if hasattr(now, "timestamp") else float(now)
        results = await _memory_jobs.run_due(current)
        for result in results:
            if result.error:
                logger.warning("memory job %s failed: %s", result.name, result.error)
            elif result.ran and result.detail:
                logger.info("memory job %s: %s", result.name, result.detail)
        return ProducerReport()

    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="memory_maintenance",
            handler=_run_memory,
            requires=("memory",),
        )
    )
    # G1 画面感知：副作用型生产者。它不产出候选（把屏幕内容变成一次主动开口属于
    # 内容工作，另立项），只负责按间隔抓一帧并让观察可读。没有执行器时整条跳过。
    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="perception_capture",
            handler=_run_perception,
            requires=("perception",),
        )
    )
    # The schedule exception is a side effect, not a candidate: the tick loop
    # surfaces nothing for this producer, and the write itself is the record.
    _producer_registry = _producer_registry.register(
        ProducerSpec(
            producer_id="schedule_exception",
            handler=_run_schedule_exception,
            requires=("companion_life", "activity"),
        )
    )
    # B2 life heartbeat: a single asyncio task ticking the life paths. The loop
    # object is always built so the runtime write entrance (R12) can start it on
    # demand; whether the task actually runs is decided below, from the operator
    # env flag or the user's last ledger decision. Scheduling and spending stay
    # separate gates: a running heartbeat only proposes candidates, and every
    # tick re-reads the live policy before she may spend anything.
    async def _life_tick(now: datetime) -> None:
        _tick_state["others_proposed"] = 0
        # Producers resolve through the registry (architecture-evolution §A1):
        # the heartbeat lists no producers by name -- gates and dependencies
        # live in the specs, and a tick asks the registry what runs NOW.
        for spec, deps in _producer_registry.resolve(ctx):
            try:
                report = await spec.handler(now=now, **deps)
            except Exception:  # noqa: BLE001 - one producer never fails the tick
                logger.warning(
                    "producer %r raised; continuing tick",
                    spec.producer_id,
                    exc_info=True,
                )
                continue
            # Push what is new so a candidate is not a secret until somebody
            # opens the initiatives page (B5). The gate still arbitrates on
            # the shell side; this only announces that candidates exist.
            if getattr(report, "candidates", None):
                if spec.producer_id != "goal_wait":
                    _tick_state["others_proposed"] += len(report.candidates)
                await surface_new_candidates(ctx.emit, report)
        # Producers first, then at most one step, so a step can act on a
        # candidate the producers just created in the same tick.
        report = await run_autonomous_step(
            now=now,
            initiatives=initiatives,
            activity=activity,
            steps=steps,
            # Read at tick time, not captured: `autonomy.configure` replaces
            # ctx.autonomy_policy, and a tick that kept using the object it was
            # built with would answer a disable command by ignoring it.
            policy=ctx.autonomy_policy,
            busy=runs.has_active_run(),
            # Awaited here: a bare coroutine passed the `> 0` comparison and
            # crashed the step path after the producers had already run.
            pending_tools=await conversations.count_proposed_tools(),
            vault_open=vault_service.status().state in {"unlocked", "missing"},
            consent_granted=(
                await activity.companion_consent_state()
            )["consented"],
        )
        if report.executed:
            logger.info(
                "autonomous step executed",
                extra={"step_id": report.step_id, "candidate_id": report.candidate_id},
            )
        # Needs hooks (needs-signal-slice §2): a finished step moves
        # competence/order -- success feeds both, a failed dispatch trims
        # competence. Best-effort by the same never-fail-the-tick rule.
        if needs is not None:
            try:
                if report.reason == "executed":
                    await needs.apply_event(
                        deltas={"competence": 0.04, "order": 0.04},
                        source="step_succeeded",
                        now_iso=now.isoformat(),
                    )
                elif report.reason == "budget_exhausted" and report.candidate_id:
                    await needs.apply_event(
                        deltas={"competence": -0.03},
                        source="step_failed",
                        now_iso=now.isoformat(),
                    )
            except Exception:  # noqa: BLE001
                logger.warning("needs step hook skipped", exc_info=True)
        # Remembered so `autonomy.status` can answer "why is she not doing
        # anything" with a fact rather than an absence.
        ctx.autonomy_last_reason = report.reason
        # Her diary (audit G-09): at most one page per local day, composed from
        # rows that already exist. It runs OFF the tick now (P-115): a real
        # generation measured ~20 s, and awaiting it froze every producer behind
        # it -- autonomy steps, needs, the presence pump. It is still started
        # from the heartbeat (autonomy spending), still once a day (the schema's
        # UNIQUE(day) is the budget), and still best-effort.
        if not _diary_task["running"]:
            _diary_task["running"] = True
            asyncio.create_task(_write_diary(now), name="diary-write")
        # P-206: 她想知道的事 -- the sweep runs on the tick, throttled to once per
        # MIN_INTERVAL_MINUTES inside the runner. It reads existing rows only and cannot
        # fail the heartbeat (the runner swallows and logs).
        await curiosity_sweep.maybe_sweep(now)

    async def _write_diary(now: datetime) -> None:
        # Off the tick on purpose: the generated page takes tens of seconds, and
        # the heartbeat must not wait for it. The guard above keeps two runs
        # from racing; the schema's UNIQUE(day) is the real budget.
        try:
            entry = await diary_writer.maybe_write(now)
            if entry is not None:
                await ctx.emit("diary.state", {"entry": entry})
        except Exception:  # noqa: BLE001 - a diary never fails the heartbeat
            # 这一天的那一页就没写：她答应过写日记，所以要看得见这次没写。
            logger.warning("diary writer skipped", exc_info=True)
        finally:
            _diary_task["running"] = False

    async def _life_snapshot_tick() -> None:
        # Life snapshot pump (architecture-evolution §A3), on its OWN loop:
        # presence updates (she's off work, the stage moved) are not autonomy
        # spending and must not sit behind AutonomyPolicy.enabled -- the
        # heartbeat is off by default, and the shell's life card would never
        # hear anything. Same change-detection discipline: a stable state
        # emits nothing (安静是正常态).
        try:
            from sora.ipc.handlers import now_local as _now_local

            snapshot: dict[str, Any] = {"life": None, "stage": None}
            if ctx.companion_life is not None:
                snapshot["life"] = await ctx.companion_life.status(_now_local())
                # The questions she is still holding (P-51): read back from the
                # lines SHE wrote in her own reading notes. The card reads this
                # snapshot, so they have to ride it.
                activity = getattr(ctx, "activity", None)
                if activity is not None:
                    try:
                        snapshot["life"]["questions"] = await activity.open_questions(
                            owner="companion"
                        )
                    except Exception:  # noqa: BLE001 - a broken read means no questions
                        logger.warning(
                            "snapshot: companion questions read failed", exc_info=True
                        )
                        snapshot["life"]["questions"] = []
                # The creations she has not finished (P-56): the same drafts her
                # private space holds, read back for the card. The snapshot is
                # pushed on a timer, so the card re-reads life.status when it
                # shows them (P-51's lesson: a snapshot is stale by the time
                # she has just written something).
                inner = getattr(ctx, "inner", None)
                if inner is not None:
                    try:
                        snapshot["life"]["impulses"] = await inner.creative_impulses()
                    except Exception:  # noqa: BLE001 - a broken read means no impulses
                        logger.warning(
                            "snapshot: companion impulses read failed", exc_info=True
                        )
                        snapshot["life"]["impulses"] = []
            if ctx.relationship is not None:
                rel = await ctx.relationship.relationship()
                snapshot["stage"] = rel.get("stage")
            # Needs ride the same pump (needs-signal-slice §3/§4): decay to
            # neutral each cycle, feed connection by the broadcast-delta of
            # this window (conversation deltas are broadcasts; the monotonic
            # counter is Core's own fact, no extra query), then project the
            # significant bands into the snapshot.
            if needs is not None:
                now_iso = clock.now().isoformat()
                seq_now = int(ctx.event_seq)
                delta_events = max(0, seq_now - _life_snapshot_pump.get("seq", seq_now))
                _life_snapshot_pump["seq"] = seq_now
                if delta_events:
                    await needs.apply_event(
                        deltas={"connection": min(0.02 * delta_events, 0.15)},
                        source="chat_activity",
                        now_iso=now_iso,
                    )
                # Work is load: a work phase drifts the cognitive-load signal
                # below neutral instead of resting it back (needs-signal-slice
                # §2 decay row). Off-duty and every override decay plainly.
                work_phase = str((snapshot.get("life") or {}).get("phase") or "")
                extra = {"rest": -0.005} if _workday_load_phase(work_phase) else None
                await needs.decay(now_iso=now_iso, extra=extra)
                snapshot["needs"] = await needs.view()
            life = snapshot.get("life") or {}
            digest_parts = [
                str(life.get("phase")),
                str(life.get("summary")),
                str(snapshot.get("stage")),
                ",".join(
                    str(i.get("label"))
                    for i in (life.get("interests") or [])[:4]
                ),
                str(
                    [
                        (n["need_id"], n["level_band"])
                        for n in (snapshot.get("needs") or {}).get("needs", [])
                        if n["level_band"] != "neutral"
                    ]
                ),
            ]
            digest = "/".join(digest_parts)
            if life and digest != _life_snapshot_pump.get("digest"):
                _life_snapshot_pump["digest"] = digest
                await ctx.emit("life.snapshot_changed", snapshot)
            # Time-aware initiative (presence, not autonomy ✓): the same pump
            # that follows her state also lets her notice the hour, a long
            # silence, or days of quiet. Zero Provider, and the ruler's day cap
            # and cooldown still apply through the speaker's own state.
            try:
                spoken = await speaker.maybe_speak_on_tick(
                    last_user_message_at=await conversations.last_user_message_at(),
                    busy=runs.has_active_run(),
                    emit=ctx.emit,
                )
                if spoken is not None:
                    logger.info("she spoke first on time: %s", spoken["initiative_id"])
            except Exception:  # noqa: BLE001 - a failed line never fails the pump
                logger.warning("time initiative skipped", exc_info=True)
            # 空闲谷巩固（学习式作息）：用户的休息谷里每天最多一次归纳，
            # 零 Provider、幂等键。关机期间不推进，重启后按当前相位现算。
            try:
                now_rhythm = clock.now()
                today = now_rhythm.astimezone().date().isoformat()
                phase = await rhythm.phase(now_rhythm)
                if consolidation_due(phase, _life_snapshot_pump.get("induct_day"), today):
                    # 尝试过就记日：phase() 背后是 28 天窗口的聚合读，
                    # 一次持续的归纳异常若不记日，谷里的每个 tick（60s）
                    # 都会重付一次读加一次异常。失败与成功同日都不再来，
                    # 下一个本地日再试。
                    _life_snapshot_pump["induct_day"] = today
                    # 先把静置的经历收成 idle：它们不再吸收新证据，但仍旧留给
                    # memory_echo 当「没聊完的话题」，而不是被当成已关闭。
                    await episodes.close_idle(now=now_rhythm)
                    await reflection.maybe_induct_from_assertions()
                    await reflection.induct_from_episodes()
            except Exception:  # noqa: BLE001 - 巩固失败不拖垮 pump
                # 这一天已经被记成「试过了」，失败就意味着今天不会有第二次：
                # 损失是整天的归纳，不是一次可选的重试。
                logger.warning("valley consolidation skipped", exc_info=True)
            # 健康看板：泵自己跑完一圈就是 runtime 健康。子步骤的失败
            # 各自被吞掉、不计入 runtime——它们有自己的日志与降级路径。
            health.report_ok("runtime")
        except Exception as exc:  # noqa: BLE001 - the pump never fails anything
            logger.warning("life snapshot pump skipped", exc_info=True)
            health.report_failure("runtime", str(exc))

    life_loop = LifeLoop(
        clock=clock,
        interval_s=60.0,
        on_tick=_life_tick,
        busy=runs.has_active_run,
        # The gate may hand back a coroutine; LifeLoop resolves awaitables, so
        # the async COUNT is read fresh each tick. Passed bare, the coroutine
        # was simply truthy: every tick deferred with "pending_tools" and the
        # heartbeat never ran at all in the real assembly.
        tools_pending=conversations.count_proposed_tools,
        vault_open=lambda: vault_service.status().state in {"unlocked", "missing"},
    )
    # The write entrance needs both probes: start for the on-demand enable,
    # running so `autonomy.status` can tell "on but not ticking" apart from
    # "on and ticking". The actual start happens in the startup try-block, so
    # a failed gateway build never leaves a ticking heartbeat behind.
    ctx.autonomy_start_heartbeat = life_loop.start
    ctx.autonomy_heartbeat_running = life_loop.running
    gateway_config = GatewayConfig.from_env(shell_token=auth_token)
    onebot_config = OneBotConfig.from_env()
    group_chatter = GroupChatter(
        clock=clock,
        level=onebot_config.group_chatter_level,
        enabled=onebot_config.group_chatter,
    )
    gateway = LocalChannelGateway(
        ctx,
        engine,
        gateway_config,
        onebot_config=onebot_config,
        group_chatter=group_chatter,
        desktop_executor=desktop_executor,
        # G3: 池的规模随节奏档（直播的弹幕量与群聊不是一个量级）。
        cadence_name=speaker_cadence.name,
    )
    ctx.gateway = gateway
    # G5: 播出警报。观众池住在网关里，所以它在网关之后才建；没有 OBS 时不存在。
    broadcast_alerts = (
        BroadcastAlerts(gateway.audience, obs_controller)
        if obs_controller is not None
        else None
    )
    ctx.broadcast_alerts = broadcast_alerts
    # G5 播出警报：副作用型生产者。观众池里的新事件触发 OBS 警报源，到期自己收。
    # 注册放在这里，因为观众池住在网关里，警报只能在网关之后建。
    async def _run_broadcast_alerts(now, alerts):  # type: ignore[no-untyped-def]
        # 观众池按单调时钟记 received_at；step 的 now 必须与它同一时间轴。
        # 心跳的 now 是墙钟，把它传进去会让窗口与新鲜度判定全体失效。
        del now
        result = await alerts.step(now=time.monotonic())
        if result.get("reason") == "fired":
            logger.info("broadcast alert fired: %s", result.get("events"))
        return ProducerReport()

    if broadcast_alerts is not None:
        _producer_registry = _producer_registry.register(
            ProducerSpec(
                producer_id="broadcast_alert",
                handler=_run_broadcast_alerts,
                requires=("broadcast_alerts",),
            )
        )
    # G7: 直播情节的驱动。观众池住在网关里，所以它在网关之后才建；
    # 陪伴档没有节目单，驱动整体不存在，心跳自然跳过这一条。
    live_story_driver = (
        LiveStoryDriver(programme, gateway.audience, live_story)
        if programme is not None
        else None
    )
    ctx.live_story_driver = live_story_driver

    # G7 直播情节：副作用型生产者。分段边界与显著事件写进经历表，
    # 幂等由 LiveStory 的轮次键保证，重复的一拍只读到 skipped。
    async def _run_live_story(now, live_story_driver):  # type: ignore[no-untyped-def]
        result = await live_story_driver.step(now=now)
        if result.get("written"):
            logger.info("live story wrote: %s", result.get("written"))
        return ProducerReport()

    if live_story_driver is not None:
        _producer_registry = _producer_registry.register(
            ProducerSpec(
                producer_id="live_story",
                handler=_run_live_story,
                requires=("live_story_driver",),
            )
        )
    # 观众回答（R4b）：默认关，SORA_AUDIENCE=answer 才打开。回答走 runs.send，
    # 与用户发一条消息是同一条链路；这一层只决定「现在答不答」。
    # G7: 回头观众的同步判定。池不查库，所以答案由这里缓存后喂进去。
    _known_viewers: set[tuple[str, str]] = set()

    async def _refresh_known_viewers() -> None:
        """把最近来过的观众读进内存。关着识别时清空。"""

        _known_viewers.clear()
        _known_viewers.update(await returning_pairs(viewers))

    def _returning_viewer(platform: str, sender: str) -> bool:
        return (platform, sender) in _known_viewers

    await _refresh_known_viewers()
    audience_reply_policy = audience_policy_from_env()
    audience_speaker: AudienceSpeaker | None = None
    if audience_reply_policy is not None:

        async def _answer_audience(candidate: Any) -> bool:
            # 观众回答走的是直播/群聊的文字版面：与桥接通道同一条规则，
            # 这个回合不合成语音。
            started = await runs.send(
                conversation_id=None,
                text=candidate.text,
                nickname=candidate.sender,
                speak=False,
            )
            return bool(started.get("run_id"))

        audience_speaker = AudienceSpeaker(
            pool=gateway.audience,
            answer=_answer_audience,
            runs=runs,
            policy=audience_reply_policy,
            clock=clock,
            # G7: 回头观众提权。池的候选判定是同步的，而查库是异步的，所以这里
            # 只读装配时那一次答案（上文 await _refresh_known_viewers()）：进程
            # 运行期间不再刷新，新观众要等下一次 Core 启动才被认出来。这个延迟
            # 可以接受——「欢迎回来」晚些说，与说错人的区别远大于这点延迟。
            returning=_returning_viewer,
        )
    ctx.audience_speaker = audience_speaker
    # P-315: the gateway store is created INSIDE that constructor, and the run
    # controller was assembled 400 lines earlier (the gateway needs ctx, and
    # ctx.runs is built first). Hand it over now so a parked gateway claim can
    # learn which run finally answered it -- otherwise the bridge sees deferred
    # forever and can never collect the late reply.
    runs.attach_gateway_store(gateway.store)
    # The boot's line: best-effort by design -- a companion who cannot find a
    # line must still start the app, and the line is hers to choose, not the
    # boot's.
    try:
        spoken = await speaker.maybe_speak(emit=ctx.emit)
        if spoken is not None:
            logger.info("she opened the conversation: %s", spoken["initiative_id"])
    except Exception:
        logger.warning("the initiative speaker stayed quiet", exc_info=True)
    return AssembledRuntime(
        ctx=ctx,
        runs=runs,
        life_loop=life_loop,
        gateway=gateway,
        embedding=embedding,
        provider_status=provider_status,
        life_snapshot_tick=_life_snapshot_tick,
        presence_pulse=presence_pulse,
        audience_speaker=audience_speaker,
        memory_tick=lambda now: _run_memory(now, memory_provider),
        share_learning=share_learning,
    )


def sealed_context(pre: StorePreflight, auth_token: str) -> CoreContext:
    """The minimal context served while a key-less boot waits for the unlock.

    Only paths and the vault service: no stores, no runtime. Handlers that check
    their store for None answer ``unavailable``; the ones that do not reach
    ``handle_command``'s generic error boundary. That asymmetry is MEASURED by the
    verifier rather than assumed here.
    """

    async def _not_ready() -> bool:
        # /health reports degraded for the whole sealed window: there is no
        # database to probe, and claiming ok would be the reassuring half-truth
        # this codebase keeps deleting.
        return False

    return CoreContext(
        token=auth_token,
        data_dir=str(pre.paths.data),
        health_fn=_not_ready,
        vault_service=pre.vault_service,
        paths=pre.paths,
        # Tells `vault.status` (and through it the shell) that this is a WAITING
        # Core rather than a broken one. Measured 2026-10-19 (U1): without this the
        # sealed window reaches the user as an app-level red banner saying
        # "该能力当前不可用（技术原因：conversation not initialized）", i.e. a locked
        # vault is presented as a failure. The shell must not have to infer the
        # state by matching an error code -- that would be a second vocabulary for
        # a fact Core already knows.
        startup_blocked=True,
        startup_block_reason="vault-locked",
    )


class SealedBoot:
    """The sealed -> assembled transition, in one place so it can be tested.

    A privacy vault has no page key at startup, so the boot builds no engine and
    serves ``sealed_context`` until the user unlocks. ``complete()`` is what the
    vault handler calls when that happens: it applies the staged work -- the
    conversion, which is the point of the whole design -- and only THEN creates the
    engine, so the ordering the conversion needs ("no engine exists yet") is
    literal rather than hopeful. Then it assembles the runtime and installs it in
    the holder, which is what makes it visible to already-connected sockets.
    """

    def __init__(
        self,
        *,
        pre: StorePreflight,
        holder: CoreContextHolder,
        auth_token: str,
        enable_sqlite_vec: bool,
    ) -> None:
        self._pre = pre
        self._holder = holder
        self._auth_token = auth_token
        self._enable_sqlite_vec = enable_sqlite_vec
        self.paths: AppPaths = pre.paths
        self.applied: list[str] = []
        self.engine: AsyncEngine | None = None
        self.runtime: AssembledRuntime | None = None

    @property
    def completed(self) -> bool:
        return self.runtime is not None

    async def complete(self) -> AssembledRuntime | None:
        """Finish the boot after an unlock. Idempotent, and resumable.

        Returns None when it was already done. The engine is recorded as soon as it
        exists so a retry after a later failure does not build a second one.
        """
        if self.runtime is not None:
            return None
        if self.engine is None:
            paths, engine, applied = await finish_store(self._pre)
            self.paths, self.engine, self.applied = paths, engine, applied
        runtime = await assemble_runtime(
            self._pre,
            self.paths,
            self.engine,
            self.applied,
            self._auth_token,
            enable_sqlite_vec=self._enable_sqlite_vec,
        )
        self.runtime = runtime
        self._holder.swap(runtime.ctx)
        return runtime


async def run_forever(
    *,
    data_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    log_dir: str | Path | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    token: str | None = None,
    enable_sqlite_vec: bool = False,
) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # The two halves are called here rather than through ``open_store`` so this
    # function can reuse the vault the preflight built and unlocked (see below).
    pre = await preflight_store(
        data_dir=data_dir,
        cache_dir=cache_dir,
        log_dir=log_dir,
    )
    auth_token = token or generate_token()
    use_sealed = pre.sealed and sealed_boot_enabled()

    paths: AppPaths = pre.paths
    applied: list[str] = []
    engine: AsyncEngine | None = None
    runtime: AssembledRuntime | None = None
    boot: SealedBoot | None = None

    if use_sealed:
        # No key exists and one can arrive: serve the minimum until the user
        # unlocks, then complete() in this same process. What the sealed context can
        # answer is deliberate -- see sealed_context.
        logger.warning(
            "sealed boot: no database key at startup (%s); waiting for the vault unlock",
            pre.reason,
        )
        holder = CoreContextHolder(sealed_context(pre, auth_token))
        boot = SealedBoot(
            pre=pre,
            holder=holder,
            auth_token=auth_token,
            enable_sqlite_vec=enable_sqlite_vec,
        )
    else:
        paths, engine, applied = await finish_store(pre)
        # Assembly is one function so the sealed path can reuse it after an unlock.
        runtime = await assemble_runtime(
            pre, paths, engine, applied, auth_token, enable_sqlite_vec=enable_sqlite_vec
        )
        # The app resolves the context through a holder: a sealed boot replaces
        # holder.current once the user unlocks (S2b), and every request and command
        # then runs against the assembled runtime -- including sockets that were
        # already open during the sealed window (see ipc/server.py).
        holder = CoreContextHolder(runtime.ctx)

    # 管理端保存配置后可请求重启：让 uvicorn 优雅退出，壳的 maybe_restart()
    # 会重新拉起 Core，新进程按白名单重读同一份配置文件。容器延后填入 server，
    # 因为 create_ipc_app_over 需要在 server 构造之前拿到这个回调。
    _server_box: list[uvicorn.Server] = []

    def _stop_core_server() -> None:
        if _server_box:
            _server_box[0].should_exit = True

    app = create_ipc_app_over(holder, restart_fn=_stop_core_server)
    # The shell reserves stdout for READY and may close its reader after startup.
    log_config = deepcopy(uvicorn.config.LOGGING_CONFIG)
    log_config["handlers"]["access"]["stream"] = "ext://sys.stderr"
    config = uvicorn.Config(
        app, host=host, port=port, log_level="info", log_config=log_config, ws="websockets"
    )
    server = uvicorn.Server(config)
    _server_box.append(server)
    original_startup = server.startup

    async def _startup(sockets=None):  # type: ignore[no-untyped-def]
        await original_startup(sockets=sockets)
        bound_port = port
        try:
            if sockets:
                bound_port = int(sockets[0].getsockname()[1])
            elif getattr(server, "servers", None):
                bound_port = int(server.servers[0].sockets[0].getsockname()[1])
        except Exception:
            bound_port = port
        if bound_port == 0:
            # Should not happen after bind; fail loudly for the shell.
            logger.error("core bound port unknown")
        print(
            f"SORA_CORE_READY version={__version__} protocol_v={PROTOCOL_V} "
            f"token={auth_token} host={host} port={bound_port} data_dir={paths.data} "
            f"migrations={','.join(applied) or 'none'}",
            flush=True,
        )

    server.startup = _startup  # type: ignore[method-assign]

    provider_status_note = (
        runtime.provider_status if runtime is not None else "(sealed: no store yet)"
    )
    logger.info("starting core providers=%s", provider_status_note)
    _pump_tasks: list[asyncio.Task[None]] = []

    async def start_runtime(rt: AssembledRuntime) -> None:
        """Start the pumps and the gateway for an assembled runtime.

        Started here rather than at construction so a failed gateway build never
        leaves a ticking heartbeat behind. In a sealed boot this runs from
        ``complete_after_unlock`` instead of before serve().
        """
        if heartbeat_should_run(autonomy_enabled(), rt.ctx.autonomy_policy):
            rt.life_loop.start()
        # B站分享学习：先把上次进程留下的 running 行结算成失败（知识写入不做
        # 二次尝试），再把没来得及开始的 pending 行接起来。
        await rt.share_learning.recover_interrupted()
        await rt.share_learning.resume_pending()
        # 记忆维护不依赖自主心跳：衰减、巩固与公开知识同步在心跳关闭时也要跑。
        _pump_tasks.append(
            asyncio.create_task(
                _pump_forever(
                    lambda: rt.memory_tick(datetime.now(UTC)),
                    interval_s=300.0,
                ),
                name="memory-maintenance-pump",
            )
        )
        # Deferred reply: a restart can happen with messages that were parked
        # while she was busy; deliver them once, then let the pump watch for
        # the moment the busy override ends.
        try:
            await rt.runs.flush_deferred()
        except Exception:  # noqa: BLE001 - parked rows survive; the pump retries
            logger.warning("startup deferred delivery failed", exc_info=True)
        _pump_tasks.append(
            asyncio.create_task(
                _pump_forever(rt.runs.flush_deferred, interval_s=30.0),
                name="deferred-reply-pump",
            )
        )
        # The snapshot pump is presence, not autonomy: always on, so the
        # life card follows her state even with the heartbeat disabled.
        _pump_tasks.append(
            asyncio.create_task(
                _pump_forever(rt.life_snapshot_tick, interval_s=90.0),
                name="life-snapshot-pump",
            )
        )
        # R3b: the fast watchdog. It asks the speaker at most once per policy
        # gap; the 90 s pump above still refreshes what the speaker reads.
        _pump_tasks.append(
            asyncio.create_task(rt.presence_pulse.run(), name="presence-pulse")
        )
        # R4b: 只在 SORA_AUDIENCE=answer 时存在；没有观众回答就没有这个循环。
        if rt.audience_speaker is not None:
            _pump_tasks.append(
                asyncio.create_task(rt.audience_speaker.run(), name="audience-speaker")
            )
        await rt.gateway.start()

    async def complete_after_unlock() -> None:
        """Sealed boot: the vault unlocked, so finish the boot in this process."""
        nonlocal paths, engine, applied, runtime
        assert boot is not None  # only installed on the sealed path
        assembled = await boot.complete()
        if assembled is None:
            return
        paths, engine, applied, runtime = boot.paths, boot.engine, boot.applied, assembled
        logger.info("sealed boot complete: store assembled after the vault unlock")
        await start_runtime(assembled)

    if use_sealed:
        assert boot is not None
        # Installed on the context the IPC layer is serving; the holder swap inside
        # complete() is what makes the assembled runtime visible to every socket.
        ctx = holder.current
        ctx.on_vault_unlocked = complete_after_unlock
    else:
        assert runtime is not None
        await start_runtime(runtime)

    try:
        await server.serve()
    finally:
        # Shutdown order (A5): the heartbeat stops before anything it could
        # observe disappear -- gateway, embedding, then engine. The pump
        # stops with it. A sealed boot that never completed has nothing to stop.
        if runtime is not None:
            await runtime.life_loop.stop()
            # G4: 在途演出是驱动自己的背景任务，与心跳同时停。
            song_driver = getattr(runtime.ctx, "song_driver", None)
            if song_driver is not None:
                await song_driver.aclose()
        for task in _pump_tasks:
            task.cancel()
        if runtime is not None:
            await runtime.gateway.close()
            # B站分享学习：先停在途任务，再关它引用的记忆 provider 与连接池。
            await runtime.share_learning.aclose()
            memory_provider = getattr(runtime.ctx, "memory", None)
            if memory_provider is not None:
                await memory_provider.close()
            await close_embedding(runtime.embedding)
            # 语音适配器持有的连接池与 embedding 同一条纪律：谁建谁关。
            # 合成器在 ctx 上（R1 起由 Core 直接驱动），识别器同样。
            await close_voice_adapters(
                runtime.ctx.synthesizer, getattr(runtime.ctx, "recognizer", None)
            )
            # G5: 播出控制自己开着一条 WebSocket，与语音适配器同一条纪律：谁建谁关。
            broadcast = getattr(runtime.ctx, "broadcast", None)
            if broadcast is not None:
                await broadcast.close()
        if engine is not None:
            # Close the session before the engine goes: the next boot measures
            # the gap from here (temporal-rituals §5), and an unclosed row
            # would make it count the time she was running as time you were
            # away.
            if runtime is not None and runtime.ctx.temporal is not None:
                try:
                    await runtime.ctx.temporal.close_session()
                except Exception:
                    logger.warning("closing the temporal session failed", exc_info=True)
            await dispose_engine(engine)
        # Release the process-global page-key resolver this vault service installed
        # in __init__. Nothing removed it before: a service that goes out of scope
        # keeps a closure over a still-unlocked vault, and the NEXT create_engine in
        # the same process would silently open a fresh database ENCRYPTED (measured
        # 2026-10-17; see VaultService.close's docstring). In a one-shot CLI process
        # this is invisible, but in-process reuse (tests today, embedded use later)
        # inherits a leak that fails as "plaintext db opened as ciphertext". Close it
        # AFTER the engine is disposed -- the resolver is not needed once the store is
        # gone, and closing earlier would race the disposal path.
        _vault_service = (
            getattr(runtime.ctx, "vault_service", None)
            if runtime is not None
            else getattr(holder.current, "vault_service", None)
        )
        if _vault_service is not None:
            _vault_service.close()
