"""ADR-06：令牌不进 URL、不进日志；鉴权是连接建立后的第一条消息。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
IPC = REPO / "core" / "src" / "sora" / "ipc"


def test_a_token_in_the_query_string_does_not_authenticate() -> None:
    """地址里带令牌不算鉴权：握手仍然要等第一条消息。"""

    test = (REPO / "tests" / "test_ipc.py").read_text(encoding="utf-8")
    assert "def test_ws_url_token_rejected" in test
    assert "/ws?token=" in test
    assert '"unauthorized"' in test


def test_the_server_never_logs_the_handshake_payload() -> None:
    """握手帧读不出来时只记「读不出来」，不记帧里的内容。"""

    source = (IPC / "server.py").read_text(encoding="utf-8")
    assert "websocket handshake frame unreadable; closing" in source
    # 记异常可以，但日志里不出现帧本身。
    for line in source.splitlines():
        if "handshake frame unreadable" in line:
            assert "frame)" not in line
            assert "payload" not in line


def test_the_auth_message_is_the_first_thing_read() -> None:
    """鉴权是第一条消息：连接建立后先要令牌，再谈别的。"""

    source = (IPC / "server.py").read_text(encoding="utf-8")
    assert "from sora.ipc.auth import tokens_match" in source
    assert "if envelope.type != CommandType.AUTH or not tokens_match(" in source
    assert 'make_error("unauthorized", "invalid or missing token")' in source

    auth = (IPC / "auth.py").read_text(encoding="utf-8")
    assert "compare_digest" in auth, "比较令牌没有用常数时间的比较"


def test_a_missing_token_is_a_startup_error_not_a_default() -> None:
    """没有令牌就不启动：不存在一个空令牌的默认值。"""

    main = (REPO / "core" / "src" / "sora" / "__main__.py").read_text(encoding="utf-8")
    assert "--token" in main
    assert "required" in main
