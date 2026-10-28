"""P-310 probe: after a parked (deferred) message is finally answered, can the
bridge find out?

deferred-reply-20261015.md §known-limits says: once Core actually delivers the park,
the `gateway_requests` row still sits at `deferred`/`run_id=None`, so the bridge can
only ever see 202 and can never collect the late reply.

This probe measures the real shape on a REAL Core assembly (gateway store + runs),
not by reading code: park a message through the gateway claim path, flush it, then
read the gateway row back and ask whether anything links it to the delivered run.
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import shutil
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
ROOT = REPO / "dist" / "_p310"


async def main() -> int:
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(REPO / "src"))

    from sora.application.conversation import ConversationStore
    from sora.gateway.store import GatewayStore
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(ROOT / "state.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    gateway = GatewayStore(engine)
    await gateway.ensure_schema()

    route, channel, mid = "qq:user-1", "qq", "msg-1"
    cid = await gateway.conversation(route, channel)
    await gateway.claim(route, mid, "digest-1", cid)
    # The message is parked while she is busy: attach() with a deferred answer is
    # exactly what run dispatch passes here.
    await gateway.attach(route, mid, {"deferred": True})
    parked_row = await gateway.get(route, mid)
    print("after park:", json.dumps({
        "status": parked_row["status"],
        "run_id": parked_row["run_id"],
        "assistant_message_id": parked_row["assistant_message_id"],
    }))

    # Now "she is around again": the deferred user message gets flipped and a run
    # answers it. Simulated at the data level, since the probe is about the gateway
    # row's linkage, not about the run machinery (that is covered elsewhere).
    await conversations.insert_message(
        conversation_id=cid, role="user", content="你在吗", status="deferred"
    )
    parked = await conversations.deferred_messages(cid)
    run_id = await conversations.create_run(conversation_id=cid, provider_profile="test")
    await conversations.mark_messages_delivered([r["id"] for r in parked], run_id)
    assistant_id = await conversations.insert_message(
        conversation_id=cid,
        role="assistant",
        content="我在",
        status="complete",
        run_id=run_id,
    )

    after_row = await gateway.get(route, mid)
    findings = {
        "status_before": parked_row["status"],
        "status_after_delivery": after_row["status"],
        "run_id_before": parked_row["run_id"],
        "run_id_after_delivery": after_row["run_id"],
        "assistant_message_id_after_delivery": after_row["assistant_message_id"],
        "delivered_run_id": run_id,
        "delivered_assistant_message_id": assistant_id,
    }
    findings["bridge_can_find_reply"] = bool(
        after_row["status"] == "completed" and after_row["assistant_message_id"]
    )
    print("after delivery:", json.dumps(findings, ensure_ascii=False))
    await dispose_engine(engine)
    print(f"PROBE_RESULT {json.dumps(findings, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))