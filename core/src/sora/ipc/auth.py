from __future__ import annotations

import secrets
from typing import Any

from sora.config import PROTOCOL_REVISION, PROTOCOL_V


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def tokens_match(expected: str, provided: str | None) -> bool:
    if not provided:
        return False
    return secrets.compare_digest(expected, provided)


def protocol_header() -> dict[str, Any]:
    return {"v": PROTOCOL_V, "revision": PROTOCOL_REVISION}
