"""A run that ends in error must say so in the chat, not render an empty bubble.

Measured 2026-10-19 on the packaged build with the user's real provider config: a
turn failed with `model_provider_timeout`; Core persisted the assistant message EMPTY
with status=error, and the chat rendered an empty bubble plus a small grey 「未完成」.
From the outside that is indistinguishable from "the app ignored my message" -- which
is exactly what the user reported. The reason existed the whole time (it is in
`runs.error` and on the terminal `conversation.run_state`), it just never reached him.

These checks pin the three links of that chain, statically, because the alternative
(spawn Core, make a provider time out, drive a real browser) is slow and flaky:

  1. `RUN_ERROR_TEXT` has a sentence per adapter failure code, keyed separately from
     CORE_ERROR_TEXT -- they are NOT make_error codes and the cross-check test must
     not demand them there;
  2. `useCompanion` turns the terminal run_state(error) into `message.errorText`;
  3. `ChatPane` renders `message.errorText` (and stops saying 「未完成」 on top of it).
"""

from __future__ import annotations

import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parents[1]
ERROR_TEXT = REPO / "shell" / "src" / "lib" / "coreErrorText.ts"
COMPANION = REPO / "shell" / "src" / "composables" / "useCompanion.ts"
CHAT = REPO / "shell" / "src" / "components" / "ChatPane.vue"
RUST = REPO / "shell" / "src-tauri" / "src" / "core_process.rs"

PROVIDER_CODES = (
    "model_provider_timeout",
    "model_provider_transport_error",
    "model_provider_http_error",
    "model_provider_protocol_error",
    "model_provider_provider_error",
)


def test_every_provider_failure_code_has_a_chinese_sentence() -> None:
    source = ERROR_TEXT.read_text(encoding="utf-8")
    block = source.split("export const RUN_ERROR_TEXT", 1)[1].split("};", 1)[0]
    for code in PROVIDER_CODES:
        assert code in block, f"{code} has no sentence: the user would see the fallback"
    for sentence in re.findall(r':\s*"([^"]+)"', block):
        assert any("\u4e00" <= ch <= "\u9fff" for ch in sentence), (
            f"RUN_ERROR_TEXT must be Chinese prose, got {sentence!r}"
        )


def test_provider_codes_are_not_claimed_as_make_error_codes() -> None:
    """Keeping the two vocabularies apart is what makes the cross-check test honest.

    CORE_ERROR_TEXT is cross-checked against Core's literal make_error codes. Provider
    failures come from the adapter (ModelProviderError), so putting them there would
    make that cross-check either fail or need a hole.
    """
    source = ERROR_TEXT.read_text(encoding="utf-8")
    core_table = source.split("export const CORE_ERROR_TEXT", 1)[1].split("};", 1)[0]
    for code in PROVIDER_CODES:
        assert code not in core_table, f"{code} belongs in RUN_ERROR_TEXT, not CORE_ERROR_TEXT"


def test_the_companion_stores_the_reason_on_the_failed_message() -> None:
    source = COMPANION.read_text(encoding="utf-8")
    assert "describeRunError" in source
    assert "errorText" in source
    run_state = source.split("conversation.run_state", 1)[1]
    assert "describeRunError(reason)" in run_state, (
        "the terminal run_state(error) must translate its reason; without this the "
        "bubble stays empty",
    )
    assert "message.errorText = describeRunError(reason)" in run_state


def test_the_chat_renders_the_error_line_and_drops_the_vague_status() -> None:
    markup = CHAT.read_text(encoding="utf-8")
    assert 'data-testid="chat-run-error"' in markup
    # The rows are rendered through the date/time wrapper, so the message is
    # reached as row.message (2026-07-20: the QQ-style time/date separator moved
    # the message into a wrapper row; the assertions follow the variable, not the
    # shape of the template).
    assert "row.message.errorText" in markup
    assert "!row.message.errorText" in markup, (
        "「未完成」 next to a sentence for the same event is noise; it must be suppressed"
    )
    assert ".chat-error" in markup, "the sentence needs a distinct style, not body text"


def test_the_timeout_is_configurable_from_the_shell_environment() -> None:
    """The shell injects allowlisted provider vars; an unlisted one never arrives.

    The allowlist is generated now (B1), so the assertions split along the same
    seam the generator does: the DECLARATION must contain the key, and the
    generated Rust file must be what the shell actually compiles. Checking the
    .rs source for the literal would pass for a key declared nowhere.
    """
    from sora.provider_env import allowlisted_keys

    assert "SORA_OPENAI_TIMEOUT_S" in allowlisted_keys(), "the timeout key is not declared"
    rust = (RUST.parent / "provider_env_generated.rs").read_text(encoding="utf-8")
    assert '"SORA_OPENAI_TIMEOUT_S"' in rust, "declared but not generated into the allowlist"
    # The hand-written file must not carry a second copy of the list.
    hand = RUST.read_text(encoding="utf-8")
    assert "PROVIDER_ENV_ALLOWLIST: [&str;" not in hand, (
        "the allowlist is hand-written again; it must stay generated"
    )
    match = re.search(r"PROVIDER_ENV_ALLOWLIST: \[&str; (\d+)\]", rust)
    assert match is not None
    count = int(match.group(1))
    declared = rust.split("PROVIDER_ENV_ALLOWLIST: [&str;", 1)[1].split("] = [", 1)[1]
    declared = declared.split("\n];", 1)[0]
    entries = [
        line.strip().rstrip(",").strip('"')
        for line in declared.splitlines()
        if line.strip().startswith('"')
    ]
    assert len(entries) == count, f"declared {count} allowlisted vars but listed {len(entries)}"
