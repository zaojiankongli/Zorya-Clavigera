"""11.9 evidence-backed growth: identity version timeline, compare, revert.

The acceptance line under test: strategy/identity changes are evidence-linked
(drift records), comparable between any two versions, and revertible without
destroying history — the timeline stays append-only.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.cognition.care_identity import IdentityEvolutionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def identity(tmp_path: Path):
    engine = await create_engine(tmp_path / "identity.db")
    await apply_migrations(engine)
    yield IdentityEvolutionStore(engine)
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_snapshot_history_is_versioned_newest_first(identity) -> None:
    await identity.snapshot_identity("稳重 倾听 陪伴", note="初版")
    await identity.snapshot_identity("稳重 倾听 幽默", note="加了幽默")
    history = await identity.history()
    assert [h["version"] for h in history] == [2, 1]
    assert history[0]["stance"] == "稳重 倾听 幽默"
    assert history[1]["note"] == "初版"


@pytest.mark.asyncio
async def test_detect_drift_records_severity_in_history(identity) -> None:
    await identity.snapshot_identity("稳重 倾听 陪伴")
    result = await identity.detect_drift("激进 冒险 领导")
    assert result["drift"] is True
    assert result["severity"] >= 0.25
    history = await identity.history()
    drifted = next(h for h in history if h["version"] == result["to_version"])
    assert drifted["drift_id"] is not None
    assert drifted["drift_severity"] == pytest.approx(result["severity"], abs=1e-3)


@pytest.mark.asyncio
async def test_compare_reports_token_diff_and_drift_linkage(identity) -> None:
    await identity.snapshot_identity("稳重 倾听 陪伴")
    await identity.detect_drift("稳重 倾听 幽默")  # small change, may not drift
    comparison = await identity.compare(1, 2)
    assert comparison["from_version"] == 1
    assert comparison["to_version"] == 2
    # CJK tokenization is per-character: 陪伴 -> 幽默 swap.
    assert comparison["added_tokens"] == ["幽", "默"]
    assert comparison["removed_tokens"] == ["伴", "陪"]
    assert 0.0 <= comparison["token_overlap"] <= 1.0
    assert comparison["drift_recorded"] == (comparison["drift_severity"] is not None)


@pytest.mark.asyncio
async def test_compare_missing_version_rejected(identity) -> None:
    await identity.snapshot_identity("稳重")
    with pytest.raises(ValueError, match="not found"):
        await identity.compare(1, 9)


@pytest.mark.asyncio
async def test_revert_appends_new_version_and_keeps_history(identity) -> None:
    await identity.snapshot_identity("稳重 倾听 陪伴")  # v1
    await identity.snapshot_identity("激进 冒险 领导")  # v2
    reverted = await identity.revert(1)
    # Revert is a forward append, not a deletion.
    assert reverted["version"] == 3
    assert reverted["stance"] == "稳重 倾听 陪伴"
    history = await identity.history()
    assert [h["version"] for h in history] == [3, 2, 1]
    assert history[0]["note"].startswith("revert to v1")
    # The current identity is now the reverted stance.
    latest = await identity.latest()
    assert latest is not None and latest["stance"] == "稳重 倾听 陪伴"


@pytest.mark.asyncio
async def test_revert_unknown_version_rejected(identity) -> None:
    await identity.snapshot_identity("稳重")
    with pytest.raises(ValueError, match="not found"):
        await identity.revert(7)


# --- WS-level IPC contract (user entry -> Core/IPC -> persistence) ---


async def _health_true() -> bool:
    return True


@pytest_asyncio.fixture
async def identity_ctx(tmp_path: Path):
    from sora.ipc import CoreContext

    engine = await create_engine(tmp_path / "ipc-identity.db")
    await apply_migrations(engine)
    store = IdentityEvolutionStore(engine)
    await store.snapshot_identity("稳重 倾听 陪伴")
    yield CoreContext(
        token="test-token-secret",
        data_dir=str(tmp_path),
        health_fn=_health_true,
        identity=store,
    )
    await dispose_engine(engine)


def test_ws_identity_history_compare_revert(identity_ctx) -> None:  # type: ignore[no-untyped-def]
    from starlette.testclient import TestClient

    from sora.ipc import create_ipc_app

    client = TestClient(create_ipc_app(identity_ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"

        ws.send_json({"v": 1, "revision": 0, "type": "identity.history", "payload": {}})
        history = ws.receive_json()
        assert history["type"] == "identity.state"
        assert [h["version"] for h in history["payload"]["history"]] == [1]

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "identity.revert",
                "payload": {"target_version": 1},
            }
        )
        reverted = ws.receive_json()
        assert reverted["payload"]["reverted"]["version"] == 2
        assert reverted["payload"]["reverted"]["stance"] == "稳重 倾听 陪伴"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "identity.compare",
                "payload": {"from_version": 1, "to_version": 2},
            }
        )
        comparison = ws.receive_json()
        assert comparison["payload"]["comparison"]["to_version"] == 2
        assert comparison["payload"]["comparison"]["added_tokens"] == []


def test_ws_identity_bad_payloads_return_identity_error(identity_ctx) -> None:  # type: ignore[no-untyped-def]
    from starlette.testclient import TestClient

    from sora.ipc import create_ipc_app

    client = TestClient(create_ipc_app(identity_ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"

        # Explicit null and missing numbers must surface as identity_error,
        # never kill the connection.
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "identity.compare",
                "payload": {"from_version": None, "to_version": 1},
            }
        )
        bad = ws.receive_json()
        assert bad["type"] == "error"
        assert bad["payload"]["code"] == "identity_error"

        ws.send_json({"v": 1, "revision": 0, "type": "identity.revert", "payload": {}})
        missing = ws.receive_json()
        assert missing["payload"]["code"] == "identity_error"

        # The same connection still works after the errors.
        ws.send_json({"v": 1, "revision": 0, "type": "identity.history", "payload": {}})
        assert ws.receive_json()["type"] == "identity.state"


@pytest.mark.asyncio
async def test_skill_capability_never_claims_without_trials(tmp_path: Path) -> None:
    # 11.9 boundary: capability may not claim ability without verified trials,
    # and a disabled capability never claims either.
    from sora.capability.skills import SkillGrowthStore

    engine = await create_engine(tmp_path / "skills.db")
    await apply_migrations(engine)
    try:
        skills = SkillGrowthStore(engine)
        cap = await skills.register_capability(name="总结长文", version="1")
        # Disabled by default: no claim even before any trial.
        assert await skills.claim_can_do(cap["capability_id"]) is False
        await skills.record_trial(
            capability_id=cap["capability_id"], outcome="success", note="首次成功"
        )
        # Verified trial alone is not enough while disabled.
        assert await skills.claim_can_do(cap["capability_id"]) is False
        await skills.set_status(cap["capability_id"], "enabled")
        assert await skills.claim_can_do(cap["capability_id"]) is True
        # Invalidation direction: failed trials drop confidence below the
        # claim threshold (0.65 -> 0.45 -> 0.25), so claims stop.
        await skills.record_trial(
            capability_id=cap["capability_id"], outcome="fail", note="校准失败"
        )
        assert await skills.claim_can_do(cap["capability_id"]) is False
        await skills.set_status(cap["capability_id"], "deprecated")
        assert await skills.claim_can_do(cap["capability_id"]) is False
    finally:
        await dispose_engine(engine)
