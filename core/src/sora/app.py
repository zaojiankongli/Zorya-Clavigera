from __future__ import annotations

import logging
import os
from copy import deepcopy
from pathlib import Path

import uvicorn
from sqlalchemy.ext.asyncio import AsyncEngine

from sora import __version__
from sora.application.activity import ActivityStore
from sora.application.conversation import ConversationStore
from sora.application.copresence import CoPresenceStore, JointAttentionStore
from sora.application.life import GoalLifeStore, InitiativeStore
from sora.application.onboarding import OnboardingService
from sora.application.vault_service import VaultService
from sora.capability.skills import SkillGrowthStore
from sora.capability.tools import ToolRuntime
from sora.cognition.care_identity import CareStore, IdentityEvolutionStore
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.episode import EpisodeStore
from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.prospective import ProspectiveStore
from sora.cognition.reflection import ReflectionStore, RetentionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.simulation import SimulationStore
from sora.cognition.store import CognitionStore
from sora.cognition.world import AttentionStore, EntityRegistry, Metacognition, Perception
from sora.cognition.world_learning import WorldLearningStore
from sora.config import PROTOCOL_V, AppPaths, resolve_paths
from sora.continuity.lineage import LineageRegistry
from sora.continuity.migration import prepare_migration, verify_migration_package
from sora.continuity.vault import Vault
from sora.gateway import GatewayConfig, LocalChannelGateway
from sora.inner.culture import SharedCultureStore
from sora.inner.inner_life import InnerLifeStore
from sora.ipc import CoreContext, create_ipc_app, generate_token
from sora.ports.embedding import build_embedding, close_embedding
from sora.ports.model import build_model
from sora.ports.model_profiles import active_profile_id
from sora.ports.status import resolve_provider_status
from sora.ports.voice import build_recognizer, build_synthesizer, list_voice_profiles
from sora.presence.temporal import TemporalRitualStore
from sora.runtime.runs import RunController
from sora.store import (
    apply_migrations,
    create_engine,
    dispose_engine,
    health_probe,
    maintain_database,
    write_app_meta,
)
from sora.store.backup import (
    apply_pending_restore,
    create_backup,
    list_backups,
    open_backup_read_only,
    stage_restore,
    verify_backup,
)

logger = logging.getLogger("sora")


async def open_store(
    *,
    data_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    log_dir: str | Path | None = None,
) -> tuple[AppPaths, AsyncEngine, list[str]]:
    paths = resolve_paths(data_dir, cache_dir, log_dir).ensure()
    # Replace Restore must complete before the engine opens (instance-continuity §4)
    pending = apply_pending_restore(paths)
    if pending is not None:
        logger.warning("applied pending restore: %s", pending)
    engine = await create_engine(paths.db_path)
    applied = await apply_migrations(engine)
    await write_app_meta(engine, core_version=__version__, protocol_v=PROTOCOL_V)
    return paths, engine, applied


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
    paths, engine, applied = await open_store(
        data_dir=data_dir,
        cache_dir=cache_dir,
        log_dir=log_dir,
    )
    auth_token = token or generate_token()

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
    vault = Vault(paths.vault_path)
    # 11.6: auto-unlock at startup (convenience via DPAPI; privacy stays
    # sealed until the user supplies the password). A failed unlock is
    # recorded and the vault left byte-identical — never an empty-db overwrite.
    vault_service = VaultService(vault)
    vault_status = await vault_service.startup_unlock()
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
    model = build_model(model_profile)
    embedding = build_embedding() if provider_status["embedding"] == "configured" else None
    cognition = CognitionStore(engine)
    entities = EntityRegistry(engine)
    attention = AttentionStore(engine)
    metacog = Metacognition(engine)
    perception = Perception()
    activity = ActivityStore(engine)
    indexing = EmbeddingIndexStore(engine, cognition=cognition, embedding=embedding)
    await indexing.ensure_space()
    emotion = AppraisalEmotionStore(engine)
    relationship = SelfRelationshipStore(engine)
    episodes = EpisodeStore(engine)
    intentions = ProspectiveStore(engine)
    goals = GoalLifeStore(engine)
    initiatives = InitiativeStore(engine)
    joint_attention = JointAttentionStore(engine)
    copresence = CoPresenceStore(engine)
    temporal = TemporalRitualStore(engine)
    culture = SharedCultureStore(engine)
    inner = InnerLifeStore(engine)
    world = WorldLearningStore(engine)
    skills = SkillGrowthStore(engine)
    simulation = SimulationStore(engine)
    reflection = ReflectionStore(engine)
    retention = RetentionStore(engine)
    voice_profile = os.environ.get("SORA_VOICE_PROFILE", "disabled")
    synthesizer = build_synthesizer(voice_profile)
    recognizer = build_recognizer()
    care = CareStore(engine)
    identity = IdentityEvolutionStore(engine)
    lineage = LineageRegistry(engine)
    await lineage.ensure()
    await retention.apply_retention()
    # Fold the WAL back into the main database once per start and refresh the
    # planner statistics the hot-path indexes depend on (retention spec §8).
    # Maintenance, not correctness: a failure must not stop Core from starting.
    try:
        await maintain_database(engine)
    except Exception:
        logger.warning("database maintenance skipped", exc_info=True)
    missed = await temporal.reconcile_missed()
    if missed:
        logger.warning("ritual occurrences marked missed: %s", len(missed))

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
        perception=perception,
        activity=activity,
        indexing=indexing,
        emotion=emotion,
        relationship=relationship,
        episodes=episodes,
        goals=goals,
        initiatives=initiatives,
        vault_service=vault_service,
        joint_attention=joint_attention,
        copresence=copresence,
        temporal=temporal,
        culture=culture,
        inner=inner,
        world=world,
        skills=skills,
        simulation=simulation,
        reflection=reflection,
        retention=retention,
        synthesizer=synthesizer,
        recognizer=recognizer,
        voice_profile=voice_profile,
        voice_profiles=list_voice_profiles(),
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
        },
        paths=paths,
    )
    tool_runtime = ToolRuntime(conversations, ctx.emit, data_dir=paths.data)
    committer = CognitiveCommitter(engine)
    runs = RunController(
        conversations,
        model,
        emit=ctx.emit,
        cognition=cognition,
        entities=entities,
        attention=attention,
        metacog=metacog,
        activity=activity,
        indexing=indexing,
        emotion=emotion,
        relationship=relationship,
        culture=culture,
        world=world,
        inner=inner,
        care=care,
        identity=identity,
        reflection=reflection,
        tools=tool_runtime,
        committer=committer,
        episodes=episodes,
        embedding=embedding,
        intentions=intentions,
        initiatives=initiatives,
    )
    ctx.runs = runs
    ctx.tools = tool_runtime
    ctx.committer = committer
    gateway = LocalChannelGateway(ctx, engine, GatewayConfig.from_env(shell_token=auth_token))
    ctx.gateway = gateway
    app = create_ipc_app(ctx)
    # The shell reserves stdout for READY and may close its reader after startup.
    log_config = deepcopy(uvicorn.config.LOGGING_CONFIG)
    log_config["handlers"]["access"]["stream"] = "ext://sys.stderr"
    config = uvicorn.Config(
        app, host=host, port=port, log_level="info", log_config=log_config, ws="websockets"
    )
    server = uvicorn.Server(config)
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

    logger.info("starting core providers=%s", provider_status)
    try:
        await gateway.start()
        await server.serve()
    finally:
        await gateway.close()
        await close_embedding(embedding)
        await dispose_engine(engine)
