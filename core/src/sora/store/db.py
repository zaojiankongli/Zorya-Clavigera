from __future__ import annotations

from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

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


def _sqlite_url(db_path: Path) -> str:
    return f"sqlite+aiosqlite:///{db_path.as_posix()}"


async def create_engine(db_path: Path) -> AsyncEngine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(_sqlite_url(db_path), pool_pre_ping=True)

    @event.listens_for(engine.sync_engine, "connect")
    def _on_connect(dbapi_connection, _record) -> None:  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    return engine


async def apply_migrations(engine: AsyncEngine) -> list[str]:
    applied: list[str] = []
    static: list[tuple[str, str]] = [
        (INITIAL_MIGRATION_ID, INITIAL_SQL),
        (ASSETS_MIGRATION_ID, ASSETS_SQL),
    ]
    async with engine.begin() as conn:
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
        for migration_id, sql in static:
            if migration_id in existing:
                continue
            for stmt in _split_statements(sql):
                await conn.execute(text(stmt))
            await conn.execute(
                text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                {"id": migration_id, "ts": _utc_now()},
            )
            applied.append(migration_id)

        if CONVERSATION_MIGRATION_ID not in existing and CONVERSATION_MIGRATION_ID not in applied:
            already = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if CONVERSATION_MIGRATION_ID not in already:
                await _apply_0004_conversation(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": CONVERSATION_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(CONVERSATION_MIGRATION_ID)

        if COGNITION_MIGRATION_ID not in applied:
            already2 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if COGNITION_MIGRATION_ID not in already2:
                await _apply_0005_cognition(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": COGNITION_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(COGNITION_MIGRATION_ID)

        if ENTITY_ATTENTION_MIGRATION_ID not in applied:
            already3 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if ENTITY_ATTENTION_MIGRATION_ID not in already3:
                await _apply_0006_entity_attention(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": ENTITY_ATTENTION_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(ENTITY_ATTENTION_MIGRATION_ID)

        if ACTIVITY_MIGRATION_ID not in applied:
            already4 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if ACTIVITY_MIGRATION_ID not in already4:
                await _apply_0007_activity(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": ACTIVITY_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(ACTIVITY_MIGRATION_ID)

        if EMBEDDING_MIGRATION_ID not in applied:
            already5 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if EMBEDDING_MIGRATION_ID not in already5:
                await _apply_0008_embedding(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": EMBEDDING_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(EMBEDDING_MIGRATION_ID)

        if EMOTION_MIGRATION_ID not in applied:
            already6 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if EMOTION_MIGRATION_ID not in already6:
                await _apply_0009_emotion(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": EMOTION_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(EMOTION_MIGRATION_ID)

        if SELF_REL_MIGRATION_ID not in applied:
            already7 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if SELF_REL_MIGRATION_ID not in already7:
                await _apply_0010_self_rel(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": SELF_REL_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(SELF_REL_MIGRATION_ID)

        if GOALS_MIGRATION_ID not in applied:
            already8 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if GOALS_MIGRATION_ID not in already8:
                await _apply_0011_goals(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": GOALS_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(GOALS_MIGRATION_ID)

        if TEMPORAL_MIGRATION_ID not in applied:
            already9 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if TEMPORAL_MIGRATION_ID not in already9:
                await _apply_0012_temporal(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": TEMPORAL_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(TEMPORAL_MIGRATION_ID)

        if SIM_MIGRATION_ID not in applied:
            already10 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if SIM_MIGRATION_ID not in already10:
                await _apply_0013_sim(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": SIM_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(SIM_MIGRATION_ID)

        if INNER_MIGRATION_ID not in applied:
            already11 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if INNER_MIGRATION_ID not in already11:
                await _apply_0014_inner(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": INNER_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(INNER_MIGRATION_ID)

        if CULTURE_MIGRATION_ID not in applied:
            already12 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if CULTURE_MIGRATION_ID not in already12:
                await _apply_0015_culture(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": CULTURE_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(CULTURE_MIGRATION_ID)

        if WORLD_MIGRATION_ID not in applied:
            already13 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if WORLD_MIGRATION_ID not in already13:
                await _apply_0016_world(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": WORLD_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(WORLD_MIGRATION_ID)

        if SKILL_MIGRATION_ID not in applied:
            already14 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if SKILL_MIGRATION_ID not in already14:
                await _apply_0017_skill(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": SKILL_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(SKILL_MIGRATION_ID)

        if REFLECT_MIGRATION_ID not in applied:
            already15 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if REFLECT_MIGRATION_ID not in already15:
                await _apply_0018_reflect(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": REFLECT_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(REFLECT_MIGRATION_ID)

        if CARE_ID_MIGRATION_ID not in applied:
            already16 = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
            if CARE_ID_MIGRATION_ID not in already16:
                await _apply_0019_care_id(conn)
                await conn.execute(
                    text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                    {"id": CARE_ID_MIGRATION_ID, "ts": _utc_now()},
                )
                applied.append(CARE_ID_MIGRATION_ID)

    async with engine.connect() as conn:
        await conn.execute(text("PRAGMA journal_mode=WAL"))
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
        return False


async def dispose_engine(engine: AsyncEngine) -> None:
    await engine.dispose()


def session_factory(engine: AsyncEngine) -> async_sessionmaker:
    return async_sessionmaker(engine, expire_on_commit=False)


def _split_statements(sql: str) -> list[str]:
    parts = [p.strip() for p in sql.split(";")]
    return [p for p in parts if p]


def _utc_now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()
