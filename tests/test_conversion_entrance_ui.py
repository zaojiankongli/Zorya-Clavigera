"""The conversion entrance must carry the caveat, not just the button.

The shell is where a user learns what convenience-mode encryption does NOT do:
the key comes from the OS account, so the converted file opens without a password
they know. A button that says "加密" without that sentence turns the feature into
the reassuring half-truth §11.6 has been removing.

There is no component-test infrastructure in shell/, so the e2e journey is the
contract for behaviour; this static guard pins the WORDING, which the e2e asserts
only via data-testid. Asserted structurally (a testid-anchored block containing the
caveat) so reflowing the markup does not break it, while dropping the sentence does.
"""

from __future__ import annotations

import pathlib
import re

import pytest

PANEL = (
    pathlib.Path(__file__).resolve().parents[1]
    / "shell" / "src" / "components" / "VaultPanel.vue"
)


@pytest.fixture
def panel_source() -> str:
    return PANEL.read_text(encoding="utf-8")


def test_the_entrance_exists_and_is_gated_on_the_plaintext_state(panel_source: str) -> None:
    """The button must be offered only while the database is actually plaintext.

    Offering it next to an "已加密" row would invite converting an already-encrypted
    database; Core refuses that, but the UI should not offer it at all.
    """
    assert 'data-testid="vault-convert"' in panel_source, (
        "the conversion entrance button is missing from the vault panel"
    )
    # The entrance block sits inside the same v-if as the plaintext row.
    assert panel_source.count('status.db_encrypted === false') >= 2, (
        "the entrance must be gated on the plaintext state, like the warning row"
    )
    assert 'data-testid="vault-convert-staged"' in panel_source, (
        "after staging, the panel must say what will happen instead of showing the button again"
    )


def test_the_entrance_is_withheld_when_conversion_cannot_run(panel_source: str) -> None:
    """A button whose request can never land is a false promise.

    Measured 2026-10-18 with real double boots: a staged conversion never lands in
    either vault mode (the conversion step precedes vault initialisation, so no page
    key exists at that moment). Core reports `conversion_supported`, and the panel
    must key the button on it -- otherwise it offers an action that is guaranteed to
    defer forever.
    """
    assert "conversion_supported" in panel_source, (
        "the panel must consult Core's conversion_supported before offering the button"
    )
    assert 'data-testid="vault-convert-unsupported"' in panel_source, (
        "when conversion cannot run, the panel must state the limitation"
    )
    # The button's condition must include the support flag, not just "not pending".
    assert re.search(
        r'v-if="!status\.conversion_pending && status\.conversion_supported"', panel_source
    ), "the button must be gated on conversion_supported"


def test_the_limitation_note_does_not_give_the_wrong_remedy(panel_source: str) -> None:
    """Negative control: the note must not prescribe unlocking the vault.

    Unlocking happens LATER in the same session, and the next startup is sealed
    again, so "unlock it" sends the user to an action that cannot change the outcome.
    The earlier text said exactly that; this test keeps it from coming back.

    UPDATED 2026-10-18 after the ordering fix: the note used to describe the problem
    as affecting BOTH vault modes ("保险库模式（隐私与便捷）都做不到"). That is no
    longer true -- a convenience vault supplies the key at startup and its staged
    conversion lands (boot matrix case "convenience / conversion staged"). Keeping the
    old wording would have "documented" a limitation the product no longer has, which
    is its own kind of lie, so the claim is now pinned in the correct direction.
    """
    assert "请先解锁保险库再安排一次转换" not in panel_source, (
        "unlocking cannot help: the key is needed at STARTUP, when the vault is "
        "sealed again -- state the reason instead of prescribing the action"
    )
    assert "保险库模式（隐私与便捷）都做不到" not in panel_source, (
        "both modes no longer fail: convenience now converts at startup, so this "
        "sentence would document a limitation the product does not have"
    )
    assert "隐私保险库在启动时是锁定的" in panel_source or "隐私保险库" in panel_source, (
        "the note must name the mode that still cannot convert, or the user cannot "
        "tell whether it applies to them"
    )
    assert "便利" in panel_source, (
        "the note must say that a convenience vault does NOT have this problem, so a "
        "user who can fix this knows they can"
    )
    assert "没有任何可用的数据库密钥来源" in panel_source, (
        "a NO-VAULT install has a different reason (no key source at all) than a "
        "privacy vault; blaming a privacy vault that does not exist would be the same "
        "class of inaccurate message this test exists to prevent"
    )
    assert "status.mode === 'privacy'" in panel_source, (
        "the two unsupported configurations must be distinguished in the template, "
        "not collapsed into one sentence"
    )


def test_the_failure_notice_does_not_embed_the_raw_core_error(panel_source: str) -> None:
    """Measured 2026-10-18 by rendering a real failure: the raw error is English.

    Core's `error` is `"conversion failed: [Errno 21] Is a directory: ..."`, and the
    notice interpolated it into the middle of a Chinese sentence, producing
    "上次转换未能完成: conversion failed: ...。重试将再次安排在下次启动时进行。" --
    which a Chinese reader cannot parse. Verified by rendering (screenshots in
    dist/vault-privacy-e2e/): the sentence is now clean and the reason is kept
    separately.

    The reason must still be PRESENT, not dropped: it is the only diagnostic the user
    (or a support thread) has once the boot log has scrolled away.
    """
    body = panel_source.split('data-testid="vault-convert-failed"', 1)
    assert len(body) == 2, "the failure notice lost its testid"
    primary = body[1].split("</p>", 1)[0]
    assert "lastConversionError" not in primary, (
        "the primary sentence must not interpolate Core's raw error; keep the "
        f"diagnostic in its own labelled element: {primary[:200]!r}"
    )
    assert 'data-testid="vault-convert-failed-reason"' in panel_source, (
        "the raw reason must be rendered separately, or the failure stops being "
        "diagnosable"
    )
    reason_block = panel_source.split('data-testid="vault-convert-failed-reason"', 1)[1]
    assert "lastConversionError" in reason_block.split("</p>", 1)[0], (
        "the labelled line is where lastConversionError belongs"
    )


def test_the_failure_notice_makes_no_data_safety_claim(panel_source: str) -> None:
    """A failure may occur INSIDE adoption, which is a documented untested case.

    Saying "data was not modified" would therefore be a guess. The earlier deferred
    text said "Nothing was modified" for the no-key case, where it is certainly true
    (nothing is attempted) -- but that reasoning does not carry over to a failure.
    """
    body = panel_source.split('data-testid="vault-convert-failed"', 1)[1].split("</p>", 1)[0]
    for claim in ("未被改动", "没有被改动", "数据未被修改", "Nothing was modified"):
        assert claim not in body, (
            "a failure can happen mid-adoption (untested), so the notice must not "
            f"promise the data is intact: {claim!r} in {body[:160]!r}"
        )


def test_the_confirmation_carries_the_convenience_mode_caveat(panel_source: str) -> None:
    """The opt-in dialog must say what convenience-mode encryption does NOT protect.

    This is the sentence that keeps "已加密" from being a half-truth. If the
    confirmation is ever simplified to a bare "确认继续吗", the user opts in without
    knowing the key comes from their OS account.
    """
    assert "stageConversion" in panel_source
    assert "confirm_plaintext_expiry" in panel_source, (
        "the shell must send the explicit acknowledgement the Core contract requires"
    )
    assert "本机" in panel_source and "不等同于密码保护" in panel_source, (
        "the confirmation must state that convenience-mode encryption does not "
        "equal password protection; without it the opt-in is uninformed"
    )
    # Scoped to the dialog construction, not the whole file: the button label and
    # the staged confirmation ALSO contain "下次启动", so a file-wide check would
    # stay green even if the dialog itself stopped saying when this happens
    # (measured: removing the dialog line survived such a check). Anchored on
    # "function stageConversion" rather than "async function ...": the handler
    # became synchronous when the refresh ordering was fixed, and the old anchor
    # made both wording tests fail on the full suite.
    fn_start = panel_source.index("function stageConversion")
    dialog_start = panel_source.index("const message", fn_start)
    dialog_end = panel_source.index('if (!window.confirm', dialog_start)
    dialog = panel_source[dialog_start:dialog_end]
    assert "下次启动" in dialog, (
        "the dialog itself must say the conversion happens on the NEXT start, "
        "not now"
    )


def test_the_confirmation_is_actually_shown_before_sending(panel_source: str) -> None:
    """Negative control: the caveat must gate the send, not merely exist.

    A dialog built but never awaited would make the wording test pass while the
    user is never asked anything. The confirm() call must happen before
    props.send, and must be able to cancel it.
    """
    fn_start = panel_source.index("function stageConversion")
    fn_end = panel_source.index("}", panel_source.index("window.confirm"))
    body = panel_source[fn_start:fn_end]
    confirm_at = body.index("window.confirm")
    send_at = body.index("props.send")
    assert confirm_at < send_at, (
        "the confirmation dialog must be shown BEFORE the command is sent, "
        "so cancelling actually cancels"
    )
    assert "if (!window.confirm" in body, (
        "a declined dialog must abort the send"
    )


def test_a_deferral_is_not_also_reported_as_a_failure(panel_source: str) -> None:
    """Found by LOOKING at a render, not by reasoning about the code.

    Measured 2026-10-18 with `shell/e2e/vault-privacy.e2e.mjs`: the panel showed BOTH
    notices for one single event -- the failure line ("上次转换未能完成… 重试将再次安排在
    下次启动时进行") and the deferred line ("已记录，但上次启动时无法完成…"). The cause was
    `lastConversionFailed` testing only `converted === false`, which is equally true for
    "we tried and it broke" and "we never tried because there was no key yet".

    Two contradictory accounts of one event is worse than either alone: the failure text
    tells the user their conversion broke and to retry, while the deferred text tells
    them nothing was attempted. The rule the docs already stated ("deferred ≠ failed")
    has to hold in the UI too, not only in the Core payload.
    """
    window = panel_source.split("const lastConversionFailed", 1)
    assert len(window) == 2, "lastConversionFailed is gone; did the panel change shape?"
    body = window[1].split("});", 1)[0]
    assert "last.deferred" in body, (
        "lastConversionFailed must exclude deferrals, or a deferral renders as a failure "
        f"as well as a deferral: {body!r}"
    )


def test_the_journey_that_found_it_still_asserts_it() -> None:
    """The e2e assertion is the behavioural half; keep it from being trimmed away."""
    import pathlib as _pathlib

    journey = (
        _pathlib.Path(__file__).resolve().parents[1]
        / "shell" / "e2e" / "vault-privacy.e2e.mjs"
    ).read_text(encoding="utf-8")
    assert 'data-testid="vault-convert-failed"' in journey, (
        "the privacy journey must assert the failure notice is ABSENT for a deferral; "
        "without it the contradiction can come back unnoticed"
    )
    assert "a deferral is not ALSO reported as a failure" in journey, (
        "the journey must name the assertion, so a failure points at the right claim"
    )


def test_the_restored_deferred_coverage_has_a_runner_and_a_fence() -> None:
    """The legacy-deferred journey is the ONLY place the deferred notice is asserted.

    S4 made that render unreachable on the default path, so it was dropped and the
    loss was recorded honestly (red-suite doc §5.1). This slice restored it with a
    dedicated legacy mode. The mode has two ways to disappear silently: delete the
    branch from the journey, or stop running it from the runner. Both are fenced here
    -- the same lesson as the assertion above, which S4 already trimmed once.
    """
    import pathlib as _pathlib

    root = _pathlib.Path(__file__).resolve().parents[1]
    journey = (root / "shell" / "e2e" / "vault-privacy.e2e.mjs").read_text(encoding="utf-8")
    runner = (root / "core" / "scripts" / "e2e_vault_privacy.py").read_text(encoding="utf-8")

    assert "PRIVACY_DEFERRED_LEGACY" in journey, (
        "the legacy-deferred mode was removed from the journey; the deferred notice "
        "then has no behavioural assertion at all"
    )
    assert "VAULT_PRIVACY_LEGACY_E2E_OK" in journey, (
        "the legacy mode must end with its own machine marker, not reuse the sealed one"
    )
    assert "SORA_SEALED_BOOT" in journey, (
        "the legacy mode must actually run the old boot path, otherwise deferred is "
        "unreachable and the branch can never pass"
    )
    assert "legacy-deferred" in runner and "VAULT_PRIVACY_LEGACY_E2E_OK" in runner, (
        "the runner must execute the legacy mode and require its marker, not only the "
        "sealed mode"
    )
    assert '"sealed"' in runner, "the runner must still execute the sealed mode"
