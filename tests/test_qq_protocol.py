"""R1–R7：QQ 官方机器人的纯编解码（``sora.gateway.adapters.qq_protocol``）。

协议事实的来源（2026-10-16 更新，勿删）
---------------------------------------
本模块的常量最初取自模型知识，**随后已对照 QQ 官方文档逐条核对**（用户提供
``bot.q.qq.com`` 文档链接，Lead 抓取核对）：opcode 表、``1 << 25`` =
``GROUP_AND_C2C_EVENT``、两个事件名、两个发送路径、``QQBot`` 鉴权前缀、
心跳 ``d`` = 上次 ``s``、被动回复 ``msg_id`` + ``msg_seq``、Identify 的
``shard``/``properties``、发送体的 ``msg_type: 0``、被动回复次数上限
（单聊 4 / 群聊 5）均已确认。

**仍是可配的推断**：``MAX_QQ_TEXT_CHARS``（1500）——官方只以错误码
``40054007`` / ``40054018`` 说"长度超限"，未给明确字符数。

**真实 QQ 号收发仍未验收**：这些用例只验证本仓库自己构造的帧形状，不证明真实
QQ 可用；全部网络交互都打本地假服务（``127.0.0.1``）。见切片文档
``docs/compose/spec/qq-official-adapter-20261016.md`` §4。

覆盖：R1 帧解析/未知 opcode、R2 心跳间隔与 last_seq、R3 identify 形状与密钥不外泄、
R4 两种事件映射（含 @ 前缀剥离）、R5 空白/未知事件丢弃、R6 分片不切断代理对、
R7 发送端点分流；另补脏事件不抛异常、发送体形状、被动回复上限与「本模块零 IO」的静态门。
"""

from __future__ import annotations

import ast
import dataclasses
import json
from pathlib import Path

import pytest

from sora.gateway.adapters import qq_protocol as qp
from sora.gateway.config import IncomingMessage

EMOJI = "\U0001f41f"  # 🐟 U+1F41F：UTF-16 里是代理对，切错就是乱码
THUMB = "\U0001f44d"  # 👍 U+1F44D：同上
BASE = "https://api.sgroup.qq.com"  # 业务 OpenAPI 基址（已按官方文档确认）


def _units(text: str) -> int:
    """UTF-16 码元数 —— 平台按这个算长度，不是码点数。"""
    return len(text.encode("utf-16-le")) // 2


def _has_lone_surrogate(text: str) -> bool:
    encoded = text.encode("utf-16-le", errors="surrogatepass")
    units = [int.from_bytes(encoded[i : i + 2], "little") for i in range(0, len(encoded), 2)]
    index = 0
    while index < len(units):
        unit = units[index]
        if 0xD800 <= unit <= 0xDBFF:
            if index + 1 >= len(units) or not 0xDC00 <= units[index + 1] <= 0xDFFF:
                return True
            index += 2
            continue
        if 0xDC00 <= unit <= 0xDFFF:
            return True
        index += 1
    return False


# --- R1: 帧解析 / 未知 opcode ------------------------------------------------


def test_parse_frame_accepts_json_object_with_int_op() -> None:
    assert qp.parse_frame('{"op": 0, "s": 7, "t": "X", "d": {}}')["op"] == qp.OP_DISPATCH
    assert qp.parse_frame(b'{"op": 10, "d": {"heartbeat_interval": 1000}}')["op"] == qp.OP_HELLO


def test_parse_frame_keeps_extra_fields_for_the_caller() -> None:
    frame = qp.parse_frame('{"op": 0, "s": 42, "t": "C2C_MESSAGE_CREATE", "d": {"id": "m1"}}')
    assert frame["s"] == 42
    assert frame["t"] == qp.EVENT_C2C
    assert frame["d"] == {"id": "m1"}


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not json",
        "[1, 2, 3]",
        '"a string"',
        "42",
        "null",
        '{"op": "0"}',
        '{"op": 1.5}',
        '{"op": true}',
        '{"op": null}',
        '{"d": {}}',
        "\udcff\xff",
    ],
)
def test_parse_frame_rejects_malformed_frames(raw: str) -> None:
    with pytest.raises(qp.ProtocolError):
        qp.parse_frame(raw)


def test_parse_frame_rejects_undecodable_bytes() -> None:
    with pytest.raises(qp.ProtocolError):
        qp.parse_frame(b"\xff\xfe\x00")


def test_parse_frame_rejects_non_string_input() -> None:
    with pytest.raises(qp.ProtocolError):
        qp.parse_frame(1234)  # type: ignore[arg-type]


def test_opcode_table_is_complete_and_distinct() -> None:
    opcodes = {
        "OP_DISPATCH": 0,
        "OP_HEARTBEAT": 1,
        "OP_IDENTIFY": 2,
        "OP_RESUME": 6,
        "OP_RECONNECT": 7,
        "OP_INVALID_SESSION": 9,
        "OP_HELLO": 10,
        "OP_HEARTBEAT_ACK": 11,
    }
    for name, value in opcodes.items():
        assert getattr(qp, name) == value, name


# --- R2: 心跳间隔来自 hello，op=1 带 d=last_seq -------------------------------


def test_parse_hello_takes_interval_from_frame() -> None:
    assert qp.parse_hello(qp.parse_frame('{"op": 10, "d": {"heartbeat_interval": 41250}}')) == (
        qp.Hello(heartbeat_interval_ms=41250)
    )
    assert qp.Hello(heartbeat_interval_ms=1000).heartbeat_interval_ms == 1000


def test_parse_hello_result_is_frozen() -> None:
    hello = qp.Hello(heartbeat_interval_ms=1000)
    with pytest.raises(dataclasses.FrozenInstanceError):
        hello.heartbeat_interval_ms = 2000  # type: ignore[misc]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"op": 10},
        {"op": 10, "d": None},
        {"op": 10, "d": []},
        {"op": 10, "d": {}},
        {"op": 10, "d": {"heartbeat_interval": 0}},
        {"op": 10, "d": {"heartbeat_interval": -1}},
        {"op": 10, "d": {"heartbeat_interval": "1000"}},
        {"op": 10, "d": {"heartbeat_interval": True}},
        {"op": 10, "d": {"heartbeat_interval": 1000.0}},
    ],
)
def test_parse_hello_rejects_missing_or_invalid_interval(payload: dict) -> None:
    with pytest.raises(qp.ProtocolError):
        qp.parse_hello(payload)


def test_heartbeat_frame_distinguishes_none_from_zero() -> None:
    # None = 还没有收到过任何序号（首条心跳）；0 是一个**有效**序号。
    # 用 0 冒充 None 会让对端把序号当成有效值而可能重推事件。
    assert qp.heartbeat_frame(last_seq=None) == {"op": qp.OP_HEARTBEAT, "d": None}
    assert qp.heartbeat_frame(last_seq=0) == {"op": qp.OP_HEARTBEAT, "d": 0}
    assert qp.heartbeat_frame(last_seq=17) == {"op": qp.OP_HEARTBEAT, "d": 17}
    assert qp.heartbeat_frame(last_seq=0)["d"] is not None


@pytest.mark.parametrize("bad", ["5", 1.5, True, b"1"])
def test_heartbeat_frame_rejects_non_int_seq(bad: object) -> None:
    with pytest.raises(qp.ProtocolError):
        qp.heartbeat_frame(last_seq=bad)  # type: ignore[arg-type]


# --- R3: identify 形状正确且不回显密钥 ---------------------------------------


def test_identify_frame_shape_and_secret_not_echoed(caplog: pytest.LogCaptureFixture) -> None:
    token = "Tok3n-ShouldNeverAppear-0123456789"
    frame = qp.identify_frame(token=token, intents=qp.INTENTS_DEFAULT)
    assert frame["op"] == qp.OP_IDENTIFY
    assert frame["d"]["token"] == token
    assert frame["d"]["intents"] == qp.INTENTS_DEFAULT
    # 官方 payload 还要求 shard 与 properties（websocket.html）。
    assert frame["d"]["shard"] == [0, 1]
    assert isinstance(frame["d"]["properties"], dict) and frame["d"]["properties"]
    assert json.loads(json.dumps(frame))["d"]["token"] == token
    assert isinstance(frame["d"]["intents"], int)
    # identify 帧**必须**携带 token（否则鉴权失败），但模块自己不得把它写进日志：
    with caplog.at_level("DEBUG"):
        qp.identify_frame(token=token, intents=qp.INTENTS_DEFAULT)
        qp.parse_frame('{"op": 2, "d": {"token": "other"}}')
        qp.event_to_message({"t": qp.EVENT_C2C, "d": {}}, account_id=token)
    assert token not in caplog.text


def test_identify_frame_shard_and_properties_are_overridable() -> None:
    frame = qp.identify_frame(
        token="t", intents=1, shard=(3, 4), properties={"$os": "linux"}
    )
    assert frame["d"]["shard"] == [3, 4]
    assert frame["d"]["properties"] == {"$os": "linux"}
    # Callers that only pass the two required args keep working (frozen
    # signature grew defaulted keywords, not required ones).
    assert qp.identify_frame(token="t", intents=1)["d"]["shard"] == [0, 1]


@pytest.mark.parametrize("bad_shard", [(0,), (0, 1, 2), "01", (0, "1"), (True, 1), None])
def test_identify_frame_rejects_a_malformed_shard(bad_shard: object) -> None:
    with pytest.raises(qp.ProtocolError):
        qp.identify_frame(token="t", intents=1, shard=bad_shard)  # type: ignore[arg-type]


def test_identify_frame_does_not_share_the_default_properties_object() -> None:
    # A mutable default leaked into every frame would let one caller's mutation
    # change what the next caller sends.
    first = qp.identify_frame(token="t", intents=1)
    first["d"]["properties"]["$os"] = "mutated"
    assert qp.identify_frame(token="t", intents=1)["d"]["properties"]["$os"] == "windows"


def test_intents_default_is_an_intent_bit() -> None:
    assert isinstance(qp.INTENTS_DEFAULT, int)
    assert qp.INTENTS_DEFAULT > 0
    assert qp.INTENTS_DEFAULT & (qp.INTENTS_DEFAULT - 1) == 0  # 单一位
    assert qp.INTENTS_DEFAULT == qp.INTENT_PUBLIC_MESSAGES


# --- R4: 单聊 / 群聊事件 → IncomingMessage ----------------------------------


def test_event_c2c_maps_user_openid() -> None:
    event = {
        "op": 0,
        "t": qp.EVENT_C2C,
        "s": 3,
        "d": {
            "id": "msg-c2c-1",
            "content": "  你好呀  ",
            "author": {"user_openid": "openid-user-1"},
        },
    }
    message = qp.event_to_message(event, account_id="app-1")
    assert isinstance(message, IncomingMessage)
    assert message.channel == "qq"
    assert message.sender_id == "openid-user-1"
    assert message.conversation_key == "openid-user-1"
    assert message.message_id == "msg-c2c-1"
    assert message.text == "你好呀"
    # 产出的对象必须能过网关自己的校验（否则下游 model_validate 会抛）。
    assert IncomingMessage.model_validate(message.model_dump()) == message


def test_event_group_at_maps_member_openid_and_group_key() -> None:
    event = {
        "t": qp.EVENT_GROUP_AT,
        "d": {
            "id": "msg-group-1",
            "content": "在吗",
            "group_openid": "openid-group-1",
            "author": {"member_openid": "openid-member-1"},
        },
    }
    message = qp.event_to_message(event, account_id="app-1")
    assert message is not None
    assert message.sender_id == "openid-member-1"
    assert message.conversation_key == "openid-group-1"
    assert message.message_id == "msg-group-1"
    assert IncomingMessage.model_validate(message.model_dump()) == message


@pytest.mark.parametrize(
    "content",
    [
        "<@!bot-openid> 你好",
        "<@!bot-openid><@!other>你好",
        "<@bot-openid> 你好",
        "  <@!bot-openid>   你好  ",
    ],
)
def test_event_strips_at_prefix(content: str) -> None:
    message = qp.event_to_message(_c2c(content), account_id="app-1")
    assert message is not None
    assert message.text == "你好"


def test_event_keeps_at_mention_inside_the_text() -> None:
    message = qp.event_to_message(_c2c("你好 <@!someone> 再见"), account_id="app-1")
    assert message is not None
    assert message.text == "你好 <@!someone> 再见"


def test_event_uses_caller_account_id() -> None:
    message = qp.event_to_message(_c2c("hi"), account_id="app-42")
    assert message is not None
    # account_id 不是 IncomingMessage 的字段，由调用方在 submit() 时传入（切片 §2.2）。
    assert "account_id" not in type(message).model_fields


def test_c2c_and_group_stay_in_separate_conversations() -> None:
    c2c = qp.event_to_message(_c2c("hi"), account_id="app-1")
    group = qp.event_to_message(
        {
            "t": qp.EVENT_GROUP_AT,
            "d": {
                "id": "m2",
                "content": "hi",
                "group_openid": "openid-group-1",
                "author": {"member_openid": "openid-member-1"},
            },
        },
        account_id="app-1",
    )
    assert c2c is not None and group is not None
    assert c2c.conversation_key != group.conversation_key


# --- R5: 空白内容 / 未知事件被丢弃，不产生空信封 ------------------------------


@pytest.mark.parametrize("content", ["", "   ", "\t\n", "<@!bot-openid>", "<@!bot-openid>   "])
def test_blank_content_is_dropped(content: str) -> None:
    assert qp.event_to_message(_c2c(content), account_id="app-1") is None


@pytest.mark.parametrize(
    "event_type",
    [
        "GROUP_MESSAGE_CREATE",
        "AT_MESSAGE_CREATE",
        "MESSAGE_CREATE",
        "C2C_MESSAGE_DELETE",
        "READY",
        "c2c_message_create",
        "",
        None,
        42,
    ],
)
def test_unknown_event_type_is_dropped(event_type: object) -> None:
    event = {"t": event_type, "d": {"id": "m1", "content": "hi", "author": {"user_openid": "u"}}}
    assert qp.event_to_message(event, account_id="app-1") is None


def test_none_event_is_not_a_message() -> None:
    assert qp.event_to_message({}, account_id="app-1") is None
    assert qp.event_to_message({"t": qp.EVENT_C2C}, account_id="app-1") is None


def test_c2c_ignores_group_only_fields() -> None:
    # 单聊事件里带着群字段（或任何多余字段）都不该影响映射。
    event = _c2c("hi")
    event["d"]["group_openid"] = None
    message = qp.event_to_message(event, account_id="app-1")
    assert message is not None
    assert message.conversation_key == "openid-user-1"


# --- 补：脏事件不抛异常（一条脏事件不该掀翻接收循环） --------------------------


@pytest.mark.parametrize(
    "data",
    [
        None,
        "not-a-dict",
        42,
        [],
        {},
        {"id": "m1"},
        {"id": "m1", "content": "hi"},
        {"id": "m1", "content": "hi", "author": "nope"},
        {"id": "m1", "content": "hi", "author": {}},
        {"id": "m1", "content": "hi", "author": {"user_openid": 1}},
        {"id": "m1", "content": "hi", "author": {"user_openid": ""}},
        {"id": 1, "content": "hi", "author": {"user_openid": "u"}},
        {"id": "m1", "content": None, "author": {"user_openid": "u"}},
        {"id": "m1", "content": 7, "author": {"user_openid": "u"}},
    ],
)
def test_dirty_events_return_none_without_raising(data: object) -> None:
    assert qp.event_to_message({"t": qp.EVENT_C2C, "d": data}, account_id="app-1") is None


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"id": "m1", "content": "hi", "author": {"member_openid": "u"}},
        {"id": "m1", "content": "hi", "group_openid": "g", "author": {"user_openid": "u"}},
        {"id": "m1", "content": "hi", "group_openid": "", "author": {"member_openid": "u"}},
    ],
)
def test_dirty_group_events_return_none_without_raising(data: object) -> None:
    assert qp.event_to_message({"t": qp.EVENT_GROUP_AT, "d": data}, account_id="app-1") is None


@pytest.mark.parametrize("event", [None, "x", 7, [], ()])
def test_non_mapping_event_returns_none(event: object) -> None:
    assert qp.event_to_message(event, account_id="app-1") is None  # type: ignore[arg-type]


def test_oversized_and_control_char_identifiers_are_dropped() -> None:
    long_openid = "u" * 129  # Identifier 上限 128
    assert qp.event_to_message(_c2c_at("hi", openid=long_openid), account_id="app-1") is None
    assert qp.event_to_message(_c2c_at("hi", message_id="m" * 200), account_id="app-1") is None
    assert qp.event_to_message(_c2c_at("hi", openid=" u1"), account_id="app-1") is None
    assert qp.event_to_message(_c2c_at("hi", openid="u\x7f1"), account_id="app-1") is None
    assert qp.event_to_message(_c2c_at("hi", openid="u\x001"), account_id="app-1") is None


def test_text_over_gateway_limit_is_dropped_not_truncated() -> None:
    assert qp.event_to_message(_c2c("x" * 4096), account_id="app-1") is not None
    assert qp.event_to_message(_c2c("x" * 4097), account_id="app-1") is None


def test_nul_and_unpaired_surrogate_text_are_dropped() -> None:
    assert qp.event_to_message(_c2c("hi\x00there"), account_id="app-1") is None
    assert qp.event_to_message(_c2c("hi\ud800there"), account_id="app-1") is None


def test_valid_emoji_text_survives_mapping() -> None:
    message = qp.event_to_message(_c2c(f"看这条 {EMOJI} 鱼"), account_id="app-1")
    assert message is not None
    assert message.text == f"看这条 {EMOJI} 鱼"


# --- R6: 分片按上限且不切断代理对 -------------------------------------------


def test_split_reply_empty_text_has_no_chunks() -> None:
    assert qp.split_reply("") == []


def test_split_reply_short_text_is_one_chunk() -> None:
    assert qp.split_reply("你好") == ["你好"]


def test_split_reply_never_splits_a_surrogate_pair() -> None:
    # 上限 8 个 UTF-16 码元：7 个 ASCII + 一个代理对（2 码元）刚好不装。
    limit = 8
    text = ("a" * 7) + EMOJI + THUMB + ("b" * 3)
    parts = qp.split_reply(text, limit=limit)
    assert "".join(parts) == text
    assert all(0 < _units(part) <= limit for part in parts)
    assert all(not _has_lone_surrogate(part) for part in parts)
    # 代理对必须整体落在某个分片里，不能被劈开：
    assert any(EMOJI in part for part in parts)
    assert any(THUMB in part for part in parts)
    assert parts[0] == "a" * 7


def test_split_reply_at_default_limit_respects_utf16_budget() -> None:
    text = "字" * 1499 + EMOJI + "尾"
    parts = qp.split_reply(text)
    assert "".join(parts) == text
    assert all(_units(part) <= qp.MAX_QQ_TEXT_CHARS for part in parts)
    assert all(not _has_lone_surrogate(part) for part in parts)
    assert parts[0] == "字" * 1499


def test_split_reply_rejects_a_limit_smaller_than_one_character() -> None:
    with pytest.raises(qp.ProtocolError):
        qp.split_reply(EMOJI, limit=1)


@pytest.mark.parametrize("bad_limit", [0, -1, True, 1.5, "10"])
def test_split_reply_rejects_invalid_limit(bad_limit: object) -> None:
    with pytest.raises(qp.ProtocolError):
        qp.split_reply("hi", limit=bad_limit)  # type: ignore[arg-type]


# --- split_reply_capped: 分片数封顶后必须在正文里留痕 -------------------------


def test_split_reply_capped_leaves_a_short_reply_untouched() -> None:
    """Nothing is dropped → byte-for-byte identical to `split_reply`."""
    text = "字" * 40  # 40 units at limit=10 → 4 shards, within max_parts=5
    parts, dropped = qp.split_reply_capped(text, limit=10, max_parts=5)
    assert dropped == 0
    assert parts == qp.split_reply(text, limit=10)


def test_split_reply_capped_marks_the_cut_instead_of_only_counting_it() -> None:
    text = "x" * 100
    parts, dropped = qp.split_reply_capped(text, limit=10, max_parts=3)
    assert dropped > 0
    assert len(parts) <= 3
    assert qp.TRUNCATION_NOTICE in parts[-1]
    assert all(qp.TRUNCATION_NOTICE not in part for part in parts[:-1])


def test_split_reply_capped_notice_stays_inside_the_size_limit() -> None:
    """The notice must not push the last shard over the per-message cap.

    Reserving room by shrinking *every* shard looks natural and is wrong: the
    same span then needs a 5th shard (4 * (1500 - 10) < 4 * 1500), which the
    platform refuses, so the notice would never be sent at all.
    """
    text = "字" * 20000
    parts, dropped = qp.split_reply_capped(
        text, limit=qp.MAX_QQ_TEXT_CHARS, max_parts=4
    )
    assert dropped > 0
    assert len(parts) == 4
    assert all(_units(part) <= qp.MAX_QQ_TEXT_CHARS for part in parts)


def test_split_reply_capped_budgets_in_utf16_units_not_code_points() -> None:
    """Non-BMP characters are 1 code point but 2 units.

    Trimming by ``text[:n]`` over-runs by one unit per emoji, which silently
    cancels the notice (the extra character forces a whole extra shard).
    """
    text = EMOJI * 4000
    parts, dropped = qp.split_reply_capped(
        text, limit=qp.MAX_QQ_TEXT_CHARS, max_parts=4
    )
    assert dropped > 0
    assert len(parts) <= 4
    assert qp.TRUNCATION_NOTICE in parts[-1]
    assert all(_units(part) <= qp.MAX_QQ_TEXT_CHARS for part in parts)
    assert all(not _has_lone_surrogate(part) for part in parts)


@pytest.mark.parametrize("kind_limit", [4, 5])
@pytest.mark.parametrize("filler", ["a", EMOJI, "中"])
def test_split_reply_capped_never_exceeds_the_shard_cap(
    kind_limit: int, filler: str
) -> None:
    """Legality invariant across sizes and character widths."""
    for count in (1, 10, 4 * qp.MAX_QQ_TEXT_CHARS, 12 * qp.MAX_QQ_TEXT_CHARS):
        parts, _ = qp.split_reply_capped(
            filler * count, limit=qp.MAX_QQ_TEXT_CHARS, max_parts=kind_limit
        )
        assert 1 <= len(parts) <= kind_limit
        assert all(_units(part) <= qp.MAX_QQ_TEXT_CHARS for part in parts)
        assert all(not _has_lone_surrogate(part) for part in parts)


# --- R7: 发送端点按单聊 / 群聊分流 ------------------------------------------


def test_send_path_routes_c2c_and_group() -> None:
    assert qp.send_path(api_base=BASE, kind="c2c", target="openid-user-1") == (
        "https://api.sgroup.qq.com/v2/users/openid-user-1/messages"
    )
    assert qp.send_path(api_base=BASE, kind="group", target="openid-group-1") == (
        "https://api.sgroup.qq.com/v2/groups/openid-group-1/messages"
    )
    assert qp.API_BASE_DEFAULT == BASE


def test_send_path_tolerates_trailing_slash_on_base() -> None:
    assert qp.send_path(api_base="https://api.example.com/", kind="c2c", target="u1") == (
        "https://api.example.com/v2/users/u1/messages"
    )


@pytest.mark.parametrize("kind", ["channel", "", "C2C", "users"])
def test_send_path_rejects_unknown_kind(kind: str) -> None:
    with pytest.raises(qp.ProtocolError):
        qp.send_path(api_base=BASE, kind=kind, target="u1")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("base", "target"),
    [("", "u1"), (BASE, ""), (None, "u1"), (BASE, None)],
)
def test_send_path_rejects_empty_inputs(base: object, target: object) -> None:
    with pytest.raises(qp.ProtocolError):
        qp.send_path(api_base=base, kind="c2c", target=target)  # type: ignore[arg-type]


def test_token_host_is_separate_from_the_business_base() -> None:
    # access-token.html puts the token endpoint on its own host; the business
    # OpenAPI lives elsewhere. Folding them together is the bug this pins.
    assert qp.TOKEN_BASE_DEFAULT == "https://api.bot.qq.com"
    assert qp.TOKEN_BASE_DEFAULT != qp.API_BASE_DEFAULT
    assert qp.TOKEN_PATH == "/app/getAppAccessToken"


# --- 发送体形状：msg_type 必须显式为 0 ----------------------------------------


def test_send_body_is_the_official_text_shape() -> None:
    body = qp.send_body(content="你好", msg_id="m1", msg_seq=1)
    assert body == {"content": "你好", "msg_type": qp.MSG_TYPE_TEXT, "msg_id": "m1", "msg_seq": 1}
    assert body["msg_type"] == 0


@pytest.mark.parametrize(
    ("content", "msg_id", "msg_seq"),
    [
        ("", "m1", 1),
        (None, "m1", 1),
        ("hi", "", 1),
        ("hi", None, 1),
        ("hi", "m1", 0),
        ("hi", "m1", -1),
        ("hi", "m1", True),
        ("hi", "m1", 1.5),
        ("hi", "m1", "1"),
    ],
)
def test_send_body_rejects_a_malformed_shape(
    content: object, msg_id: object, msg_seq: object
) -> None:
    with pytest.raises(qp.ProtocolError):
        qp.send_body(content=content, msg_id=msg_id, msg_seq=msg_seq)  # type: ignore[arg-type]


# --- 被动回复次数上限：单聊 4 / 群聊 5 ----------------------------------------


def test_passive_reply_limits_match_the_official_numbers() -> None:
    assert qp.MAX_PASSIVE_REPLIES_C2C == 4
    assert qp.MAX_PASSIVE_REPLIES_GROUP == 5
    assert qp.passive_reply_limit("c2c") == 4
    assert qp.passive_reply_limit("group") == 5


def test_passive_reply_limit_rejects_an_unknown_kind() -> None:
    with pytest.raises(qp.ProtocolError):
        qp.passive_reply_limit("channel")  # type: ignore[arg-type]


# --- 静态门：本模块必须是纯的（零 IO） --------------------------------------


def test_protocol_module_has_no_io_imports() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "core"
        / "src"
        / "sora"
        / "gateway"
        / "adapters"
        / "qq_protocol.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    forbidden = {"httpx", "websockets", "aiohttp", "requests", "socket", "os", "random", "time"}
    assert not (imported & forbidden), f"qq_protocol must stay pure, found {imported & forbidden}"
    assert "sora.gateway.config" in source  # 复用网关的 IncomingMessage，不自己造模型


# --- 测试辅助 ---------------------------------------------------------------


def _c2c(content: str) -> dict:
    return _c2c_at(content)


def _c2c_at(
    content: str,
    *,
    openid: str = "openid-user-1",
    message_id: str = "msg-c2c-1",
) -> dict:
    return {
        "op": qp.OP_DISPATCH,
        "t": qp.EVENT_C2C,
        "d": {"id": message_id, "content": content, "author": {"user_openid": openid}},
    }
