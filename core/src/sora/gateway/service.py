from __future__ import annotations

import asyncio
import hashlib
import socket
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any

import uvicorn
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.gateway.adapters.qq_bot import QqBotAdapter
from sora.gateway.config import (
    MAX_REPLY_CHARS,
    MAX_TEXT_CHARS,
    GatewayConfig,
    IncomingMessage,
    MessageKey,
    QqBotConfig,
)
from sora.gateway.http import GatewayError, create_gateway_app
from sora.gateway.store import GatewayStore, route_key


class _EmbeddedServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self):
        # The desktop IPC server owns process signals and Core shutdown.
        yield


@dataclass
class _Job:
    route: str
    message_id: str
    conversation_id: str
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    reason: str = "cancelled"
    task: asyncio.Task | None = None
    run_id: str | None = None


class LocalChannelGateway:
    def __init__(
        self,
        ctx: Any,
        engine: AsyncEngine,
        config: GatewayConfig,
        *,
        qq_config: QqBotConfig | None = None,
    ) -> None:
        self.ctx = ctx
        self.config = config
        self.store = GatewayStore(engine)
        self.state = "misconfigured" if config.error else "disabled"
        if config.enabled and not config.error:
            self.state = "starting"
        self.error = config.error
        self.port: int | None = None
        # Native adapters are outbound (QQ pushes events to us), so they do not
        # go through the loopback listener -- but they do share this gateway's
        # claims, dedupe, admission lock and run ownership. Holding them here
        # (rather than on CoreContext) keeps their lifecycle in one place:
        # start()/close() below. See adapters/qq_bot.py.
        self.adapters: dict[str, Any] = {}
        if qq_config is not None and qq_config.configured:
            self.adapters[QqBotAdapter.name] = QqBotAdapter(self, qq_config)
        # True once the claim tables exist and stale claims are recovered. The
        # HTTP path additionally needs the listener; a native adapter does not,
        # so an unrelated port conflict must not take the QQ path down with it.
        self._dispatch_ready = False
        self._started = False
        self._admission = asyncio.Lock()
        self._jobs: dict[tuple[str, str], _Job] = {}
        self._server: _EmbeddedServer | None = None
        self._server_task: asyncio.Task | None = None
        self._socket: socket.socket | None = None
        if config.enabled and not config.error and (not config.token or config.token == ctx.token):
            self.state, self.error = "misconfigured", "invalid_token"

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.config.enabled,
            "state": self.state,
            "platforms": sorted({binding.channel for binding in self.config.bindings}),
            "binding_count": len(self.config.bindings),
            "endpoint": (
                f"http://127.0.0.1:{self.port}/v1/messages"
                if self.state == "listening" and self.port
                else None
            ),
            "inflight": len(self._jobs),
            "max_inflight": self.config.max_inflight,
            "max_text_chars": MAX_TEXT_CHARS,
            "timeout_s": self.config.timeout_s,
            "error": self.error,
            # Only adapters that are actually enabled (credentials present, or a
            # credential error worth surfacing). Zero config lists nothing.
            "native_adapters": sorted(self.adapters),
            "adapters": {
                name: adapter.status() for name, adapter in sorted(self.adapters.items())
            },
        }

    async def desktop_snapshot(self) -> dict:
        conversations = await self.store.desktop_conversations()
        if conversations is None:
            return await self.ctx.conversations.snapshot()
        if not conversations:
            return {"conversation_id": None, "conversations": [], "messages": []}
        snapshot = await self.ctx.conversations.snapshot(conversations[0]["id"])
        snapshot["conversations"] = conversations
        return snapshot

    async def start(self) -> None:
        """Prepare shared storage, open the listener, start every adapter.

        Re-entrant on purpose: adapters can be registered after the first call
        (a platform added at runtime, or a test pointing one at a local fake
        service), and each one still needs the shared claim tables. Everything
        inside is idempotent.
        """
        first = not self._started
        self._started = True
        # Storage is shared: the loopback listener and every outbound adapter
        # take claims from the same tables. Prepare it before either path runs.
        # A gateway whose config was rejected (invalid token/allowlist) has
        # nothing to prepare -- touching the schema for it would be a side
        # effect of a configuration error, which is exactly what the existing
        # zero-config contract forbids.
        if (self.state == "starting" or self.adapters) and not self._dispatch_ready:
            failure = await self._prepare_storage()
            if failure is not None:
                if self.state == "starting":
                    self.state, self.error = "unavailable", failure
                for adapter in self.adapters.values():
                    adapter.mark_unavailable(failure)
                return
        if first and self.state == "starting":
            await self._start_listener()
        for adapter in self.adapters.values():
            await adapter.start()

    async def _prepare_storage(self) -> str | None:
        """Create/recover the claim tables. Error code, or None when ready."""
        if self.ctx.runs is None or self.ctx.conversations is None:
            return "core_unavailable"
        try:
            await self.store.ensure_schema()
            await self.store.recover()
        except Exception:
            return "storage_unavailable"
        self._dispatch_ready = True
        return None

    async def _start_listener(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", self.config.port))
            sock.listen(32)
            sock.setblocking(False)
        except OSError:
            sock.close()
            self.state, self.error = "unavailable", "bind_failed"
            return
        self._socket = sock
        config = uvicorn.Config(
            create_gateway_app(self),
            host="127.0.0.1",
            port=self.config.port,
            log_config=None,
            access_log=False,
            proxy_headers=False,
            ws="none",
            lifespan="off",
            limit_concurrency=32,
            timeout_keep_alive=2,
            timeout_graceful_shutdown=5,
        )
        self._server = _EmbeddedServer(config)
        self._server_task = asyncio.create_task(self._serve(sock))
        for _ in range(500):
            if self._server.started:
                self.port = sock.getsockname()[1]
                self.state = "listening"
                return
            if self._server_task.done():
                break
            await asyncio.sleep(0.01)
        self.state, self.error = "unavailable", "listener_failed"
        self._server.should_exit = True
        await asyncio.gather(self._server_task, return_exceptions=True)
        sock.close()

    async def _serve(self, sock: socket.socket) -> None:
        try:
            await self._server.serve(sockets=[sock])
        except Exception:
            self.error = "listener_failed"
        finally:
            if self.state not in {"stopping", "stopped"}:
                self.state, self.error = "unavailable", "listener_failed"
                self.port = None

    async def close(self) -> None:
        # Outbound adapters go first: they are the ones with runs in flight, and
        # they stop through the same ``cancel()`` the loopback bridge uses.
        # Closing them is not conditional on the listener ever having started.
        for adapter in self.adapters.values():
            with suppress(Exception):
                await adapter.close()
        self._dispatch_ready = False
        if self.state in {"disabled", "misconfigured", "stopped"}:
            return
        async with self._admission:
            self.state = "stopping"
            jobs = list(self._jobs.values())
            for job in jobs:
                job.reason = "interrupted"
                job.stop.set()
        await asyncio.gather(
            *(job.task for job in jobs if job.task), return_exceptions=True
        )
        if self._server is not None:
            self._server.should_exit = True
        if self._server_task is not None:
            await asyncio.gather(self._server_task, return_exceptions=True)
        if self._socket is not None:
            self._socket.close()
        self.port, self.state = None, "stopped"

    async def submit(self, message: IncomingMessage, account_id: str) -> tuple[dict, int]:
        route = route_key(message, account_id)
        identity = (route, message.message_id)
        digest = hashlib.sha256(message.text.encode("utf-8")).hexdigest()
        async with self._admission:
            # Gate on storage readiness, not on the loopback listener's state.
            # A native adapter (QQ pushes events to us) reaches submit() without
            # the HTTP listener ever binding -- that is the whole point of
            # §2.2 -- and `test_adapter_works_without_the_loopback_listener`
            # pins it: the gateway is `disabled` with `port is None` while the
            # adapter still runs a real Core turn. Keying this on
            # `state == "listening"` would make every outbound adapter dead on
            # arrival, and the failure would look like "the reply never came"
            # rather than like a state check.
            if not self._dispatch_ready:
                raise GatewayError("unavailable", 503)
            row = await self.store.get(*identity)
            duplicate = row is not None
            if row is not None and row["request_hash"] != digest:
                raise GatewayError("idempotency_conflict", 409)
            job = self._jobs.get(identity)
            if row and not job and row["status"] in {"pending", "running", "cancelling"}:
                # A disconnected caller can lose control immediately after claim
                # commit. No job owns that claim; never leave retries pending forever.
                await self.store.finish(route, message.message_id, "interrupted")
            if row is None:
                if any(j.route == route for j in self._jobs.values()):
                    raise GatewayError("conversation_busy", 409, retry=True)
                if len(self._jobs) >= self.config.max_inflight:
                    raise GatewayError("gateway_busy", 429, retry=True)
                cid = await self.store.conversation(route, message.channel)
                if self.ctx.runs.active_run_for(cid):
                    raise GatewayError("conversation_busy", 409, retry=True)
                await self.store.claim(route, message.message_id, digest, cid)
                job = _Job(route, message.message_id, cid)
                self._jobs[identity] = job
                job.task = asyncio.create_task(self._execute(job, message.text))
        if job and job.task:
            # A disconnected/retried HTTP request never owns the Core run's lifetime.
            await asyncio.wait({job.task}, timeout=self.config.response_wait_s)
        return await self._response(message, route, duplicate=duplicate)

    async def cancel(self, key: MessageKey, account_id: str) -> tuple[dict, int]:
        route = route_key(key, account_id)
        identity = (route, key.message_id)
        async with self._admission:
            row = await self.store.get(*identity)
            if row is None:
                raise GatewayError("not_found", 404)
            job = self._jobs.get(identity)
            if job:
                job.stop.set()
            elif row["status"] in {"pending", "running", "cancelling"}:
                await self.store.finish(route, key.message_id, "interrupted")
        if job and job.task:
            await asyncio.wait({job.task}, timeout=self.config.response_wait_s)
        return await self._response(key, route, duplicate=True)

    async def _response(self, key: MessageKey, route: str, *, duplicate: bool) -> tuple[dict, int]:
        row = await self.store.get(route, key.message_id)
        if row is None:
            raise GatewayError("not_found", 404)
        status = row["status"]
        if status == "deferred":
            # The row is `deferred` (that status *is* the park queue, read by
            # `conversation.deferred_messages`), but the bridge vocabulary has
            # no such word: to a sender a parked message is simply not answered
            # yet. Reporting the storage status verbatim would leak an internal
            # state name onto the wire and change the shape every existing
            # bridge already parses, so the wire stays `pending`.
            status = "pending"
        reply = None
        code = row["error_code"]
        if status == "completed":
            outcome = await self.store.outcome(row)
            if (
                not outcome
                or outcome["run_status"] != "complete"
                or outcome["message_status"] != "complete"
                or outcome["reply_text"] is None
            ):
                status, code = "unavailable", "reply_unavailable"
            elif len(outcome["reply_text"]) > MAX_REPLY_CHARS:
                status, code = "failed", "reply_too_large"
            elif self._provider_error(outcome):
                status, code = "failed", "run_failed"
            else:
                reply = outcome["reply_text"]
        payload = {
            **key.model_dump(include={"channel", "sender_id", "conversation_key", "message_id"}),
            "status": status,
            "duplicate": duplicate,
        }
        if reply is not None:
            payload["reply_text"] = reply
        if code:
            payload["error"] = {"code": code}
        http_status = {
            "completed": 200,
            "pending": 202,
            "running": 202,
            "cancelling": 202,
            # A parked message is **accepted**, not refused: the reply hold means
            # "kept and answered when she is around again". Without this entry
            # the map raised KeyError on the deferred claim, which the HTTP
            # layer surfaced as a 500/409 -- telling the sender their message
            # had failed at exactly the moment the product promises to keep it.
            "deferred": 202,
            "cancelled": 409,
            "interrupted": 409,
            "timed_out": 504,
            "failed": 502,
            "unavailable": 410,
        }[status]
        return payload, http_status

    @staticmethod
    def _provider_error(outcome: dict) -> bool:
        # The existing compatible-model adapter turns transport failures into text.
        # Do not forward its response body/exception diagnostic to a bridge.
        return outcome["provider_profile"] == "openai-compatible-default" and any(
            marker in (outcome["reply_text"] or "")
            for marker in (
                "\uff08\u6a21\u578b\u7f51\u5173\u9519\u8bef ",
                "\uff08\u65e0\u6cd5\u8fde\u63a5\u6a21\u578b\u7f51\u5173\uff1a",
            )
        )

    async def _settle(self, job: _Job) -> bool:
        row = await self.store.get(job.route, job.message_id)
        outcome = await self.store.outcome(row) if row and row["run_id"] else None
        if outcome is None:
            return False
        status = outcome["run_status"]
        if status == "complete" and outcome["message_status"] == "complete":
            if self._provider_error(outcome):
                await self.store.finish(job.route, job.message_id, "failed", "run_failed")
            else:
                await self.store.finish(job.route, job.message_id, "completed")
        elif status == "cancelled":
            await self.store.finish(job.route, job.message_id, "cancelled")
        elif status == "error":
            await self.store.finish(job.route, job.message_id, "failed", "run_failed")
        else:
            return False
        return True

    async def _execute(self, job: _Job, text: str) -> None:
        stop_reason = None
        stop_error = None
        try:
            async with asyncio.timeout(self.config.timeout_s):
                if job.stop.is_set():
                    await self.store.finish(job.route, job.message_id, job.reason)
                    return
                nickname = None
                if self.ctx.onboarding is not None:
                    try:
                        nickname = (await self.ctx.onboarding.snapshot()).nickname
                    except Exception:
                        pass
                started = await self.ctx.runs.send(
                    conversation_id=job.conversation_id, text=text, nickname=nickname
                )
                if started.get("deferred"):
                    # The reply hold parked this message: "kept and answered
                    # when she is around again", not a failure. `send` answers
                    # a parked message with `{"deferred": True, ...}` and **no
                    # run_id**, so reading `started["run_id"]` here raised
                    # KeyError, the fail-soft catch below relabelled it
                    # `interrupted`, and a late-night message was told it had
                    # failed. Record the park and return without dispatching:
                    # there is no run to settle.
                    await self.store.attach(job.route, job.message_id, started)
                    return
                job.run_id = started["run_id"]
                await self.store.attach(job.route, job.message_id, started)
                while True:
                    if await self._settle(job):
                        return
                    if job.stop.is_set():
                        await self._stop_run(job, job.reason)
                        return
                    try:
                        await asyncio.wait_for(job.stop.wait(), timeout=0.05)
                    except TimeoutError:
                        pass
        except TimeoutError:
            # Before send returns, a turn may have been persisted without its run
            # identity. Stop dispatch and retain the claim; never guess a latest run.
            stop_reason = "timed_out" if job.run_id else "interrupted"
        except asyncio.CancelledError:
            stop_reason = "interrupted"
        except Exception:
            stop_reason = "failed" if job.run_id else "interrupted"
            stop_error = "run_failed"
        finally:
            if stop_reason:
                try:
                    await self._stop_run(job, stop_reason, stop_error)
                except Exception:
                    # A durable pending claim prevents replay even if storage is down.
                    self.state, self.error = "unavailable", "storage_unavailable"
            self._jobs.pop((job.route, job.message_id), None)

    async def _stop_run(self, job: _Job, reason: str, error: str | None = None) -> None:
        if job.run_id:
            if await self._settle(job):
                return
            await self.store.finish(job.route, job.message_id, "cancelling")
            await self.ctx.runs.cancel(job.run_id)
            row = await self.store.get(job.route, job.message_id)
            outcome = await self.store.outcome(row)
            if outcome and outcome["run_status"] == "complete":
                if await self._settle(job):
                    return
        await self.store.finish(job.route, job.message_id, reason, error)
