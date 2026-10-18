"""Every gateway/adapter error VALUE the shell can render must have a Chinese sentence.

WHY THIS EXISTS
---------------
The previous slice (``test_core_error_text_covers_codes.py``) fixed the IPC **code**
family and closed by naming a second family it deliberately did NOT measure:

    shell 里还有别的地方自己拼 Core 文本（例如 ChannelsPanel 的
    ``连接失败：${adapter.error}`` —— 适配器的错误，不是 IPC code，本轮没管、没量它是否英文）

Measured 2026-10-19: ``gateway.status`` carries ``error`` (the listener/gateway
state) and ``adapters[*].error`` (each adapter), produced in
``core/src/sora/gateway/{config,service}.py`` and ``adapters/qq_bot.py``. They
are English snake_case codes -- ``listener_failed``, ``invalid_credentials``,
``send_rejected`` -- and ``ChannelsPanel`` rendered them as the whole message:
its ``role="alert"`` line was ``{{ error || gateway?.error || adapterError }}``.

This test keeps the shell table (``shell/src/lib/gatewayErrorText.ts``) honest in
both directions, and -- because what missed a real code last round was the
*probe* itself -- it unit-tests the scanner against a snippet carrying every
shape a code can arrive in.
"""

from __future__ import annotations

import ast
import json
import pathlib
import re
from collections.abc import Iterator

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
GATEWAY = REPO / "core" / "src" / "sora" / "gateway"
SHELL_MAP = REPO / "shell" / "src" / "lib" / "gatewayErrorText.ts"
PANEL = REPO / "shell" / "src" / "components" / "ChannelsPanel.vue"

# The attribute/field names that carry an error value into those two payload keys.
ERROR_FIELDS = {"error", "last_error"}


def _target_names(node: ast.Assign) -> list[str]:
    """Names bound by an assignment, with tuple targets flattened."""
    out: list[str] = []
    for target in node.targets:
        items = target.elts if isinstance(target, ast.Tuple) else [target]
        for item in items:
            if isinstance(item, ast.Attribute):
                out.append(item.attr)
            elif isinstance(item, ast.Name):
                out.append(item.id)
    return out


def _error_values(node: ast.Assign) -> Iterator[ast.AST]:
    """The value expression(s) that land in an error field.

    Paired positionally for ``self.state, self.error = "unavailable", failure``:
    taking the whole right-hand side would also collect ``"misconfigured"`` from
    ``self.state, self.error = "misconfigured", "invalid_token"`` -- a string that
    is a STATE, not an error code -- and the orphan check below would then demand
    a Chinese sentence for it.
    """
    targets: list[ast.AST] = []
    for target in node.targets:
        targets.extend(target.elts if isinstance(target, ast.Tuple) else [target])
    values = list(node.value.elts) if isinstance(node.value, ast.Tuple) else None
    for index, target in enumerate(targets):
        name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", None)
        if name not in ERROR_FIELDS:
            continue
        if values is not None and len(values) == len(targets):
            yield values[index]
        else:
            yield node.value


def _value_constants(node: ast.AST | None) -> set[str]:
    """String constants that can BE the value of an expression.

    Deliberately narrow, and the narrowness is the point: ``ast.walk`` over
    ``str(payload.get("error", {}).get("code") or "unavailable")`` would collect
    ``"error"`` -- a dict KEY, not a code -- and the orphan check would then demand
    a sentence for it.
    """
    if node is None:
        return set()
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, (ast.Tuple, ast.List)):
        if not node.elts:
            return set()
        return set().union(*(_value_constants(item) for item in node.elts))
    if isinstance(node, ast.BoolOp):  # ``x or "unavailable"``
        return set().union(*(_value_constants(value) for value in node.values))
    if isinstance(node, ast.IfExp):
        return _value_constants(node.body) | _value_constants(node.orelse)
    if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords:
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name in {"str", "repr"}:
            return _value_constants(node.args[0])
    return set()


def _called_names(node: ast.AST) -> set[str]:
    out: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            func = sub.func
            out.add(func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", ""))
    return out


def _reads_code_of(expr: ast.AST, bound: str) -> bool:
    """True for `<bound>.code` -- an exception carrying a code, not a message."""
    return (
        isinstance(expr, ast.Attribute)
        and expr.attr == "code"
        and isinstance(expr.value, ast.Name)
        and expr.value.id == bound
    )


def _exception_codes(tree: ast.AST) -> set[str]:
    """Codes carried by *raised exceptions* into an error field.

    This pass exists because of a survivor: renaming a raise site
    (`raise _SessionFailure("token_rejected")` -> `"token_refused"`) stayed green,
    since the old literal also appeared at another site. A new session-failure
    code would have reached the panel as an English token with nothing to catch
    it -- and that family (token/gateway/heartbeat) is the one most likely to
    change.

    Scoped on purpose: only classes bound by an `except ... as name` whose handler
    reads `name.code` (directly, or through a function that stores that parameter
    into an error field). `ProtocolError` is caught next to it but never stores
    `.code`, so its ~19 English messages stay out of the table.
    """
    param_sinks: dict[str, int] = {}
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        params = [arg.arg for arg in function.args.args]
        for node in ast.walk(function):
            if isinstance(node, ast.Assign) and ERROR_FIELDS & set(_target_names(node)):
                for value in _error_values(node):
                    if isinstance(value, ast.Name) and value.id in params:
                        param_sinks[function.name] = params.index(value.id)

    raised: set[str] = set()
    for handler in ast.walk(tree):
        if not isinstance(handler, ast.ExceptHandler) or handler.name is None:
            continue
        reads = False
        for node in ast.walk(handler):
            if isinstance(node, ast.Assign) and ERROR_FIELDS & set(_target_names(node)):
                for value in _error_values(node):
                    reads = reads or _reads_code_of(value, handler.name)
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                if name in param_sinks:
                    reads = reads or any(_reads_code_of(arg, handler.name) for arg in node.args)
        if not reads:
            continue
        types = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        for cls in types:
            if isinstance(cls, ast.Name):
                raised.add(cls.id)

    codes: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
            continue
        func = node.exc.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        # `retry=True` is backpressure, and qq_bot.py:675-682 deliberately clears
        # last_error for it: it never reaches the panel as a failure.
        if name in raised and not any(kw.arg == "retry" for kw in node.exc.keywords):
            if node.exc.args:
                codes |= _value_constants(node.exc.args[0])
    return codes


def error_codes_from_source(text: str) -> set[str]:
    """Every string constant that can reach ``gateway.status()``'s error fields.

    Five shapes, all present in the gateway package today:

    1. ``self.error = "..."`` (and the positionally paired tuple form)
    2. ``SomeConfig(error="...")``
    3. ``adapter.mark_unavailable("...")``
    4. ``return "..."`` from a function whose result is bound to a name that is
       then assigned to an error field (``failure = await self._prepare_storage()``
       ... ``self.state, self.error = "unavailable", failure``) -- without this
       pass ``core_unavailable``/``storage_unavailable`` are invisible.
    5. A code carried by a raised exception and stored from its `.code`
       (``_fail(exc.code)``) -- see ``_exception_codes``.
    """
    tree = ast.parse(text)

    tainted_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and ERROR_FIELDS & set(_target_names(node)):
            for value in _error_values(node):
                tainted_names |= {n.id for n in ast.walk(value) if isinstance(n, ast.Name)}

    tainted_functions: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and set(_target_names(node)) & tainted_names:
            tainted_functions |= _called_names(node.value)

    codes: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and ERROR_FIELDS & set(_target_names(node)):
            for value in _error_values(node):
                codes |= _value_constants(value)
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg in ERROR_FIELDS:
                    codes |= _value_constants(keyword.value)
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name == "mark_unavailable" and node.args:
                codes |= _value_constants(node.args[0])
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name not in tainted_functions:
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Return):
                codes |= _value_constants(sub.value)
    return codes | _exception_codes(tree)


def gateway_codes() -> set[str]:
    codes: set[str] = set()
    for path in sorted(GATEWAY.rglob("*.py")):
        codes |= error_codes_from_source(path.read_text(encoding="utf-8"))
    return codes


def _state_values(node: ast.Assign) -> Iterator[ast.AST]:
    """The value(s) assigned to a `state` field -- same pairing as `_error_values`.

    Kept separate rather than generalised so the recorded mutations stay
    reproducible: MUT8 attacks the pairing line inside `_error_values`.
    """
    targets: list[ast.AST] = []
    for target in node.targets:
        targets.extend(target.elts if isinstance(target, ast.Tuple) else [target])
    values = list(node.value.elts) if isinstance(node.value, ast.Tuple) else None
    for index, target in enumerate(targets):
        name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", None)
        if name != "state":
            continue
        if values is not None and len(values) == len(targets):
            yield values[index]
        else:
            yield node.value


def gateway_states() -> set[str]:
    """Every `state` value Core can put in `gateway.status` (the chip's text).

    The same panel renders this in a status chip, and the first recorded render
    showed the user "misconfigured" -- so it gets the same treatment as a code.
    """
    states: set[str] = set()
    for path in sorted(GATEWAY.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and "state" in set(_target_names(node)):
                for value in _state_values(node):
                    states |= _value_constants(value)
    return states


def _table(export: str) -> dict[str, str]:
    text = SHELL_MAP.read_text(encoding="utf-8")
    block = text.split(f"export const {export}", 1)
    assert len(block) == 2, f"{export} is gone from the shell mapping module"
    body = block[1].split("};", 1)[0]
    entries = dict(re.findall(r'^\s*([a-z_]+):\s*"([^"]+)",\s*$', body, flags=re.M))
    assert entries, f"the {export} table parsed as empty"
    return entries


def shell_entries() -> dict[str, str]:
    return _table("GATEWAY_ERROR_TEXT")


def shell_state_entries() -> dict[str, str]:
    return _table("GATEWAY_STATE_TEXT")


# --------------------------------------------------------------------------- #
# The scanner is tested first: a scanner that silently stops seeing a shape is
# how the previous round's probe missed a real code, and nothing below would
# have gone red.
# --------------------------------------------------------------------------- #

SHAPES = '''
class Adapter:
    def plain(self):
        self.error = "plain_assign"

    def paired(self):
        self.state, self.error = "misconfigured", "paired_assign"

    def kwargs(self):
        return Config(error="kwarg_code")

    def marked(self):
        adapter.mark_unavailable("marked_unavailable")

    def remote(self, payload):
        self.last_error = str(payload.get("error", {}).get("code") or "or_default")

    def dynamic(self, exc):
        self.last_error = exc.code

    def unrelated(self):
        self.other_field = "not_an_error"
        return "not_returned_anywhere"

    async def start(self):
        failure = await self._prepare()
        self.state, self.error = "unavailable", failure

    async def _prepare(self):
        return "returned_from_tainted"


class Runner:
    def _sink(self, code):
        self.last_error = code

    def loop(self):
        try:
            self._session()
        except SessionFailure as exc:
            self._sink(exc.code)

    def direct(self):
        try:
            self._session()
        except DirectFailure as exc:
            self.last_error = exc.code

    def busy(self):
        try:
            self._session()
        except RetryFailure as exc:
            self._send(exc.code)

    def _send(self, code):
        self.last_error = code

    def refused(self):
        raise SessionFailure("session_code")
        raise DirectFailure("direct_code")
        raise RetryFailure("retry_code", retry=True)
        raise OtherFailure("other_code")
'''


def test_the_scanner_sees_every_shape_a_code_can_arrive_in() -> None:
    codes = error_codes_from_source(SHAPES)
    assert codes == {
        "plain_assign",
        "paired_assign",
        "kwarg_code",
        "marked_unavailable",
        "or_default",
        "returned_from_tainted",
        "session_code",
        "direct_code",
    }, f"the scanner sees {sorted(codes)}; a shape is missing or over-collected"
    # Negative controls: the dict key is not a code, a non-error attribute is not
    # an error, an untainted function's return is not one, and the STATE half of a
    # paired assignment is not one either.
    assert "error" not in codes, "a dict key was collected as a code"
    assert "not_an_error" not in codes, "a value assigned to a non-error field was collected"
    assert "not_returned_anywhere" not in codes, "an untainted function's return was collected"
    assert "misconfigured" not in codes, "the state half of a paired assignment was collected"
    assert "retry_code" not in codes, (
        "a retry=True raise was collected; backpressure is not a failure"
    )
    assert "other_code" not in codes, "a raise from an unbound exception class was collected"


def test_the_scan_still_covers_the_shapes_that_need_a_second_pass() -> None:
    """Positive control for the two harder shapes (paired assignment, tainted
    return). If a rewrite quietly stops handling them, the coverage test below
    still passes while four production codes fall back to the generic sentence."""
    codes = gateway_codes()
    for code in ("bind_failed", "listener_failed", "core_unavailable", "storage_unavailable"):
        assert code in codes, f"{code} vanished from the scan; the scanner lost a shape"


# --------------------------------------------------------------------------- #
# The table and Core, in both directions.
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def codes() -> set[str]:
    found = gateway_codes()
    assert len(found) >= 12, (
        f"the scan found only {len(found)} codes; it is not reading the package"
    )
    return found


# Independently enumerated 2026-10-19 by *driving* Core -- bad configurations, a
# real port conflict, a stub listener, and the adapter's session ladder -- and
# reading `.error` back, rather than by the static scan above. That second pass is
# why this list exists: the first version of this test scanned for literals only
# and saw 16 of these 33, so 17 real codes would have reached the panel as bare
# English tokens while the suite stayed green.
#
# It is a declared expectation, not a snapshot: a code listed here that no longer
# appears in the package is a rename somebody has to review (see
# `test_every_expected_code_still_exists_in_the_package`), not a line to delete.
EXPECTED_CODES = frozenset(
    """
    bind_failed connection_lost core_unavailable gateway_malformed gateway_rejected
    gateway_request_failed heartbeat_timeout hello_timeout idempotency_conflict
    invalid_allowlist invalid_api_base invalid_credentials invalid_enabled invalid_limits
    invalid_token invalid_token_base_url listener_failed no_authorized_senders not_found
    protocol_error reply_too_large reply_unavailable run_failed send_failed send_rejected
    shared_shell_token storage_unavailable token_malformed token_rate_limited token_rejected
    token_request_failed unexpected_error unavailable
    """.split()
)


def test_every_gateway_error_value_has_a_chinese_sentence(codes: set[str]) -> None:
    """Both sources must be covered: what the scanner derives, and what driving
    Core showed. Without an entry the user sees only the generic fallback plus an
    English code."""
    missing = sorted((codes | EXPECTED_CODES) - set(shell_entries()))
    assert not missing, (
        "these gateway/adapter error values have no Chinese sentence in "
        f"shell/src/lib/gatewayErrorText.ts: {missing}. Without an entry the user "
        "sees only the generic fallback plus an English code."
    )


def _string_literals() -> set[str]:
    """Every string constant in the package, by AST -- not by searching the text.

    Searching the text passed the mutation that renamed Core's code, because
    `heartbeat_timeout` also appears inside a docstring ("On a missed ACK the loop
    raises `_SessionFailure(\"heartbeat_timeout\")`"). A docstring is not code: it
    does not raise anything. A docstring is one big constant, so it can only match
    a code that is the *entire* docstring."""
    found: set[str] = set()
    for path in GATEWAY.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.add(node.value)
    return found


def test_every_expected_code_still_exists_in_the_package() -> None:
    """Rot guard for the declared list: each code must still be a real string
    constant in the gateway package. A rename in Core turns this red instead of
    leaving an entry that describes nothing."""
    literals = _string_literals()
    gone = sorted(code for code in EXPECTED_CODES if code not in literals)
    assert not gone, (
        f"these expected codes are no longer string literals in core/src/sora/gateway: {gone}. "
        "Either the code was renamed (update the entry and this list) or removed."
    )


def test_the_shell_map_has_no_entry_core_cannot_produce(codes: set[str]) -> None:
    """The scanner and the enumeration together are the complete set; an entry in
    neither describes nothing a user can reach."""
    orphans = sorted(set(shell_entries()) - codes - EXPECTED_CODES)
    assert not orphans, (
        f"these codes are in the shell map but neither source can produce them: {orphans}. "
        "Either the code was renamed (update the entry) or removed (drop it)."
    )


def test_every_sentence_is_chinese_and_distinct() -> None:
    entries = shell_entries()
    cjk = re.compile(r"[\u4e00-\u9fff]")
    not_chinese = sorted(code for code, text in entries.items() if not cjk.search(text))
    assert not not_chinese, f"these entries are not Chinese: {not_chinese}"

    seen: dict[str, str] = {}
    duplicates: list[str] = []
    for code, text in sorted(entries.items()):
        if text in seen:
            duplicates.append(f"{code} == {seen[text]} ({text})")
        seen[text] = code
    assert not duplicates, f"distinct codes must not share one sentence: {duplicates}"

    # An entry equal to the FALLBACK is indistinguishable from having no entry:
    # the user reads the same generic sentence either way. (MUT4 in the core
    # family's mutation run survived exactly this gap until it was closed.)
    fallback = re.search(r'GATEWAY_ERROR_FALLBACK\s*=\s*"([^"]+)"', SHELL_MAP.read_text("utf-8"))
    assert fallback is not None, "GATEWAY_ERROR_FALLBACK is gone; the mapping has no default"
    same = sorted(code for code, text in entries.items() if text == fallback.group(1))
    assert not same, f"these codes map to the generic fallback {fallback.group(1)!r}: {same}"


# --------------------------------------------------------------------------- #
# The same payload also carries the gateway's STATE, rendered in a status chip.
# --------------------------------------------------------------------------- #

# "ready" is tolerated, not produced: the status contract says "listening", older
# shells rendered "ready", and ChannelsPanel accepts both. Anything else outside
# the scan is an entry describing a state this Core cannot reach.
TOLERATED_STATES = frozenset({"ready"})


def test_every_gateway_state_has_a_chinese_label() -> None:
    states = gateway_states()
    entries = shell_state_entries()
    assert states, "the state scan found nothing; it is not reading the package"
    missing = sorted(states - set(entries))
    assert not missing, (
        f"these gateway states have no Chinese label in shell/src/lib/gatewayErrorText.ts: "
        f"{missing}. The chip would show the user the raw English token."
    )
    extra = sorted(set(entries) - states - TOLERATED_STATES)
    assert not extra, f"these labels describe a state Core cannot set: {extra}"

    cjk = re.compile(r"[\u4e00-\u9fff]")
    not_chinese = sorted(code for code, text in entries.items() if not cjk.search(text))
    assert not not_chinese, f"these state labels are not Chinese: {not_chinese}"

    # "listening" and "ready" are the SAME fact under two names, so sharing one
    # label is intended; any OTHER shared label means two states read alike.
    by_label: dict[str, list[str]] = {}
    for code, text in sorted(entries.items()):
        by_label.setdefault(text, []).append(code)
    shared = {text: codes for text, codes in by_label.items() if len(codes) > 1}
    assert shared == {"可用": ["listening", "ready"]}, (
        f"unexpected shared state labels: {shared}. Distinct states must read distinctly."
    )


def test_the_panel_renders_the_gateway_state_through_the_mapping() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert "gatewayStateLabel(value.state)" in panel, (
        "the gateway status chip must go through the state mapping"
    )
    assert "label: value.state" not in panel, (
        "the raw state token is back in the chip; that is the defect this replaced"
    )


# --------------------------------------------------------------------------- #
# The static scan is cross-checked against the real configs: those codes are
# reachable by running Core's own parsing, so they are asserted by behaviour
# rather than by inference.
# --------------------------------------------------------------------------- #


def test_the_configs_really_produce_the_codes_the_shell_covers() -> None:
    from sora.gateway.config import GatewayConfig, QqBotConfig

    table = shell_entries()
    shell_token = "S" * 40
    token = "T" * 40
    allowlist = json.dumps([{"channel": "qq", "account_id": "bot-a", "sender_id": "owner"}])
    gateway = {
        "SORA_GATEWAY_ENABLED": "1",
        "SORA_GATEWAY_TOKEN": token,
        "SORA_GATEWAY_ALLOWLIST": allowlist,
    }
    credentials = {"SORA_QQ_APP_ID": "1234567890", "SORA_QQ_APP_SECRET": "s" * 32}

    produced: dict[str, str] = {}
    for environ, expected in [
        ({"SORA_GATEWAY_ENABLED": "true"}, "invalid_enabled"),
        ({"SORA_GATEWAY_ENABLED": "1"}, "invalid_token"),
        (gateway | {"SORA_GATEWAY_TOKEN": shell_token}, "shared_shell_token"),
        (gateway | {"SORA_GATEWAY_ALLOWLIST": "{not-a-list}"}, "invalid_allowlist"),
        (gateway | {"SORA_GATEWAY_TIMEOUT_S": "121"}, "invalid_limits"),
    ]:
        config = GatewayConfig.from_env(shell_token=shell_token, environ=environ)
        produced[config.error or ""] = f"GatewayConfig{environ}"
        assert config.error == expected, f"{environ} produced {config.error!r}, not {expected!r}"
    for environ, expected in [
        ({"SORA_QQ_APP_SECRET": "s"}, "invalid_credentials"),
        (credentials | {"SORA_QQ_API_BASE": "http://api.sgroup.qq.com"}, "invalid_api_base"),
        (
            credentials | {"SORA_QQ_TOKEN_BASE_URL": "http://api.sgroup.qq.com"},
            "invalid_token_base_url",
        ),
        (credentials | {"SORA_QQ_ALLOWED_SENDERS": "[]"}, "invalid_allowlist"),
        (credentials, "no_authorized_senders"),
    ]:
        config = QqBotConfig.from_env(environ=environ)
        produced[config.error or ""] = f"QqBotConfig{environ}"
        assert config.error == expected, f"{environ} produced {config.error!r}, not {expected!r}"

    uncovered = sorted(code for code in produced if code not in table)
    assert not uncovered, (
        "these codes are produced by driving Core's own config paths, and the shell has "
        f"no sentence for them: {uncovered} ({[produced[c] for c in uncovered]})"
    )


# --------------------------------------------------------------------------- #
# The mapping only helps where the value becomes user-visible text.
# --------------------------------------------------------------------------- #


def test_the_panel_renders_gateway_errors_through_the_mapping() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'from "../lib/gatewayErrorText"' in panel, "ChannelsPanel no longer imports the mapping"
    assert "describeGatewayError(adapter.error)" in panel, (
        "the per-adapter row must go through the mapping"
    )
    assert "describeGatewayError(gateway.value.error)" in panel, (
        "the gateway-wide alert must go through the mapping"
    )
    assert "{{ error || gatewayError || adapterError }}" in panel, (
        "the role=alert expression must render the mapped text"
    )
    # The exact shapes that showed an English code as the whole message.
    assert "连接失败：${adapter.error}" not in panel, (
        "the raw adapter code is back in the row detail; that is the defect this replaced"
    )
    assert "{{ error || gateway?.error || adapterError }}" not in panel, (
        "the raw gateway code is back in the alert; that is the defect this replaced"
    )
    # The adopt path's ref is filled from a Tauri command, which rejects with a
    # plain English sentence ("CryptProtectData failed"). It needs a Chinese
    # sentence in front for the same reason the codes do.
    assert "渠道设置没能生效" in panel, "the adopt failure no longer carries a Chinese sentence"
