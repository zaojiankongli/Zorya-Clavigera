# G5：播出控制（obs-websocket）。
#
# 三条边界在这里被钉住：默认关、只连 loopback、失败只降级。用内存里的假对端驱动
# 真实的请求/响应配对逻辑，协议形状取 obs-websocket v5。

from __future__ import annotations

import asyncio
import json

from sora.capability.broadcast import (
    DEFAULT_SCENES,
    ObsConfig,
    ObsController,
    _loopback,
    scene_for,
)


class _FakeObs:
    """按请求类型回答的假 OBS。记录收到的每一帧。

    它会先说 Hello（op 0），收到 Identify（op 1）后回 Identified（op 2）——与真实
    obs-websocket v5 的顺序一致，否则握手那一步验不了。
    """

    def __init__(self, *, accept: bool = True, challenge: bool = True) -> None:
        self.received: list[dict] = []
        self.accept = accept
        self.closed = False
        self._outbox: asyncio.Queue[str | None] = asyncio.Queue()
        self.identify: dict | None = None
        hello: dict = {"op": 0, "d": {"rpcVersion": 1}}
        if challenge:
            hello["d"]["authentication"] = {"challenge": "abc", "salt": "def"}
        self._outbox.put_nowait(json.dumps(hello))

    async def send(self, data: str) -> None:
        frame = json.loads(data)
        if frame.get("op") == 1:
            self.identify = frame
            identified = {"op": 2, "d": {"negotiatedRpcVersion": 1}}
            self._outbox.put_nowait(json.dumps(identified))
            return
        # 只记请求帧：Identify 是握手，不是一次请求，混进来会污染按 requestType
        # 建索引的断言。
        self.received.append(frame)
        request_id = frame["d"]["requestId"]
        reply = {
            "op": 7,
            "d": {
                "requestId": request_id,
                "requestStatus": {"result": self.accept},
                "responseData": {},
            },
        }
        encoded = json.dumps(reply)

        # 回复必须「稍后」到达：在 send 里同步塞进队列时，等待方（读取循环）正在
        # 被调用方的 _send_lock 挡住，于是它读不到、请求超时。真实 OBS 也是另起
        # 一条路径回包的，这里用 create_task 还原那个时序。
        async def _reply_later() -> None:
            await asyncio.sleep(0)
            await self._outbox.put(encoded)

        asyncio.create_task(_reply_later())

    async def close(self) -> None:
        self.closed = True
        self._outbox.put_nowait(None)

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        item = await self._outbox.get()
        if item is None:
            raise StopAsyncIteration
        return item


def _controller(fake: _FakeObs | None = None, *, password: str = "pw", scenes=None):
    fake = fake or _FakeObs()

    async def connect(_url: str) -> _FakeObs:
        return fake

    controller = ObsController(
        ObsConfig(url="ws://127.0.0.1:4455", password=password),
        scenes=scenes,
        connect=connect,
    )
    return controller, fake


# --- 配置门 ---


def test_obs_is_off_without_a_password() -> None:
    config = ObsConfig.from_env(environ={})
    assert config.usable is False
    assert config.configured is False


def test_a_password_makes_it_usable() -> None:
    config = ObsConfig.from_env(environ={"SORA_OBS_PASSWORD": "pw"})
    assert config.usable is True
    assert config.url == "ws://127.0.0.1:4455"


def test_a_non_loopback_url_is_a_visible_error() -> None:
    config = ObsConfig.from_env(
        environ={"SORA_OBS_PASSWORD": "pw", "SORA_OBS_URL": "ws://10.0.0.5:4455"}
    )
    assert config.error == "non_loopback_url"
    assert config.usable is False, "播出软件的控制口令不该发到别的机器上"


def test_loopback_detection() -> None:
    assert _loopback("ws://127.0.0.1:4455")
    assert _loopback("ws://localhost:4455")
    assert not _loopback("ws://10.0.0.5:4455")
    assert not _loopback("not a url")


def test_scene_mapping_is_declared_and_overridable() -> None:
    assert set(DEFAULT_SCENES) == {"open", "talk", "respond", "song", "break"}
    assert scene_for("talk") == "主段"
    assert scene_for("song") == "歌曲"
    assert scene_for("talk", {"talk": "我的主场景"}) == "我的主场景"
    assert scene_for("unknown") is None


# --- 握手与认证 ---


async def test_the_handshake_sends_identify_and_waits_for_identified() -> None:
    controller, fake = _controller()
    assert await controller.connect() is True
    assert fake.identify is not None
    assert fake.identify["op"] == 1
    assert fake.identify["d"]["rpcVersion"] == 1
    await controller.close()


async def test_the_password_is_proved_by_challenge_not_sent_in_clear() -> None:
    """v5 的认证是 sha256 挑战应答：口令本身不上线。"""

    controller, fake = _controller()
    assert await controller.connect() is True
    assert fake.identify is not None
    proof = fake.identify["d"]["authentication"]
    assert isinstance(proof, str) and proof
    assert "pw" not in json.dumps(fake.identify), "口令不该出现在 Identify 帧里"
    await controller.close()


def test_the_auth_proof_matches_the_documented_recipe() -> None:
    """sha256( base64( sha256(password+salt) ) + challenge ) 再 base64。"""

    import base64
    import hashlib

    from sora.capability.broadcast import _obs_auth

    expected_secret = hashlib.sha256(b"pw" + b"salt").digest()
    encoded = base64.b64encode(expected_secret).decode()
    expected = base64.b64encode(
        hashlib.sha256((encoded + "challenge").encode()).digest()
    ).decode()
    assert _obs_auth("pw", "challenge", "salt") == expected


async def test_a_server_that_never_says_hello_fails_the_connect() -> None:
    """不完成握手时 connect 返回 False，而不是留下一条半死的连接。"""

    class _Silent(_FakeObs):
        def __init__(self) -> None:
            super().__init__()
            # 把 Hello 换成一条不相干的帧。
            self._outbox = asyncio.Queue()
            self._outbox.put_nowait(json.dumps({"op": 5, "d": {}}))

    controller, _fake = _controller(_Silent())
    assert await controller.connect() is False
    assert controller.connected is False


async def test_a_hello_without_a_challenge_still_identifies() -> None:
    """服务端没开认证时不带 authentication 字段。"""

    controller, fake = _controller(_FakeObs(challenge=False))
    assert await controller.connect() is True
    assert fake.identify is not None
    assert "authentication" not in fake.identify["d"]
    await controller.close()

# --- 请求/响应 ---


async def test_connect_sends_a_version_probe() -> None:
    controller, fake = _controller()
    assert await controller.connect() is True
    assert controller.connected is True
    assert fake.received[0]["d"]["requestType"] == "GetVersion"
    await controller.close()


async def test_switching_a_scene_sends_the_request_once() -> None:
    controller, fake = _controller()
    await controller.connect()
    result = await controller.switch_scene("open")
    assert result["ok"] is True
    assert result["scene"] == "开场"
    types = [frame["d"]["requestType"] for frame in fake.received]
    assert types.count("SetCurrentProgramScene") == 1
    await controller.close()


async def test_switching_to_the_same_scene_is_a_no_op() -> None:
    controller, fake = _controller()
    await controller.connect()
    await controller.switch_scene("open")
    before = len(fake.received)
    again = await controller.switch_scene("open")
    assert again.get("unchanged") is True
    assert len(fake.received) == before, "同一个场景不重复发请求"
    await controller.close()


async def test_a_break_segment_switches_to_its_own_scene() -> None:
    controller, _fake = _controller()
    await controller.connect()
    result = await controller.switch_scene("break")
    assert result["scene"] == "休息"
    await controller.close()


async def test_an_unmapped_kind_does_not_switch() -> None:
    controller, fake = _controller(scenes={"open": "开场"})
    await controller.connect()
    before = len(fake.received)
    result = await controller.switch_scene("talk")
    assert result["ok"] is False
    assert result["error"] == "no_scene_for_kind"
    assert len(fake.received) == before
    await controller.close()


async def test_a_refused_request_is_reported_not_raised() -> None:
    controller, _fake = _controller(_FakeObs(accept=False))
    await controller.connect()
    result = await controller.switch_scene("open")
    assert result["ok"] is False
    assert controller.current_scene is None
    assert controller.counters["failed"] >= 1
    await controller.close()


async def test_source_visibility_and_mute_carry_their_fields() -> None:
    controller, fake = _controller()
    await controller.connect()
    await controller.set_source_visible(scene="开场", source="叠图层", visible=True)
    await controller.set_muted(source="她的声音", muted=True)
    by_type = {frame["d"]["requestType"]: frame["d"] for frame in fake.received}
    assert by_type["SetSceneItemEnabled"]["requestData"] == {
        "sceneName": "开场",
        "sourceName": "叠图层",
        "sceneItemEnabled": True,
    }
    assert by_type["SetInputMute"]["requestData"] == {
        "inputName": "她的声音",
        "inputMuted": True,
    }
    await controller.close()


async def test_requests_before_connect_fail_cleanly() -> None:
    controller, _fake = _controller()
    result = await controller.switch_scene("open")
    assert result["ok"] is False
    assert result["error"] == "not_connected"


async def test_status_reports_the_scene_and_counters() -> None:
    controller, _fake = _controller()
    await controller.connect()
    await controller.switch_scene("talk")
    status = controller.status()
    assert status["configured"] is True
    assert status["usable"] is True
    assert status["connected"] is True
    assert status["scene"] == "主段"
    assert status["counters"]["scene_changes"] == 1
    await controller.close()

class _RequestSendRaises(_FakeObs):
    """握手正常，发请求帧时连接已经断了。"""

    async def send(self, data: str) -> None:
        if json.loads(data).get("op") == 6:
            raise RuntimeError("socket gone")
        await super().send(data)


async def test_a_probe_failure_leaves_the_controller_disconnected() -> None:
    """探活失败必须断开：留一条废连接时 connected 为真，同步与警报会一直对它发请求。"""

    controller, fake = _controller(_FakeObs(accept=False))
    assert await controller.connect() is False
    assert controller.connected is False
    assert fake.closed is True
    assert controller.status()["connected"] is False


async def test_a_handshake_that_blows_up_in_send_just_fails_the_connect() -> None:
    """建连阶段抛异常只降级：connect 的契约是返回假，不把异常丢给启动流程。"""

    controller, fake = _controller(_RequestSendRaises())
    assert await controller.connect() is False
    assert controller.connected is False
    assert fake.closed is True


async def test_a_send_failure_is_reported_not_raised() -> None:
    """请求发不出去时按契约返回 ok=False，并且不留 pending 条目。"""

    controller, fake = _controller()
    assert await controller.connect() is True

    async def boom(data: str) -> None:
        raise RuntimeError("socket gone")

    fake.send = boom  # type: ignore[method-assign]
    result = await controller.request("GetVersion")
    assert result == {"ok": False, "error": "disconnected"}
    assert controller.counters["failed"] == 1
    assert controller._pending == {}
    await controller.close()

def test_status_carries_the_configuration_error() -> None:
    """地址不是本机是可见错误，而 status() 是它唯一能出现的地方。"""

    config = ObsConfig.from_env(environ={"SORA_OBS_PASSWORD": "pw", "SORA_OBS_URL": "ws://10.0.0.5:4455"})
    assert config.error == "non_loopback_url"
    status = ObsController(config).status()
    assert status["configured"] is True
    assert status["usable"] is False
    assert status["error"] == "non_loopback_url"
