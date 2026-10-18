"""Payload accessors shared by the IPC handlers.

Handlers read untrusted input out of `Envelope.payload`, and several of them did
it with a bare `int(...)`:

    limit = int(envelope.payload.get("limit", 10))

Measured 2026-10-18: sending `{"limit": "abc"}` to `metacog.claims` raises
`ValueError` out of the handler. The dispatcher catches it, so the session
survives, but the client receives `internal_error: command failed` and Core logs
it at exception level -- for what is a malformed request, not a failure. Ten call
sites used that shape.

`sora.protocol.make_error` is the answer the caller should have received, so the
helpers below return an envelope instead of a value when the input is bad:

    limit, error = bounded_int(envelope.payload, "limit", default=10, maximum=500)
    if error is not None:
        return error

Deliberately not exceptions: an IPC handler's job is to answer every request with
a well-formed envelope, and a helper that raises would just move the same problem
one frame up.
"""

from __future__ import annotations

from typing import Any

from sora.protocol import Envelope, make_error

#: What `limit` may be when the caller does not say. Small on purpose: these feed
#: payloads that are rendered or put in a prompt.
DEFAULT_LIMIT = 10
#: The ceiling for any caller-supplied limit. **Measured 2026-10-18, not guessed**
#: (round 46 wrote down that it was chosen): a `confidence_claims` row is ~183
#: bytes of JSON, so a `metacog.claims` reply at this ceiling is **89.5 KiB** of
#: envelope — visible but not a transport problem. Raise or lower only with a new
#: measurement: halving it would break nothing today (no shell consumer exists),
#: but silently shrinking an API bound is the kind of change that reads as a fix
#: while breaking a future caller.
MAX_LIMIT = 500

#: The ceiling for a caller-supplied *version number*.
#:
#: Deliberately not ``MAX_LIMIT``: that bounds a list size, and the two are
#: different questions. `identity_versions.version` increments once per identity
#: change, so a long-lived install is nowhere near 500 -- a request asking for
#: version 800 is a real lookup, not a scan. The bound exists to reject the
#: absurd (and, before this, ``{"from_version": "abc"}`` produced
#: ``identity_error: invalid literal for int() with base 10: 'abc'`` -- an
#: exception message where a request-shaped answer belonged).
MAX_VERSION = 10**9


def bounded_int(
    payload: dict[str, Any],
    key: str,
    *,
    default: int,
    minimum: int = 1,
    maximum: int = MAX_LIMIT,
) -> tuple[int | None, Envelope | None]:
    """Read an integer from a payload, or the error envelope to answer with.

    Returns ``(value, None)`` on success and ``(None, error)`` on bad input. A
    missing key yields ``default``; an explicit ``null`` does too, because
    clients serialise absent fields as null often enough that rejecting it would
    be a worse contract than accepting it.
    """
    raw = payload.get(key, default)
    if raw is None:
        raw = default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None, make_error(
            "invalid_request", f"{key} must be an integer"
        )
    if value < minimum or value > maximum:
        return None, make_error(
            "invalid_request",
            f"{key} must be between {minimum} and {maximum}",
        )
    return value, None
