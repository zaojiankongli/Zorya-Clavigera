"""Redaction must not destroy the evidence it is protecting.

The eval harness redacts secrets by literal substring replacement. That is the
right instinct and a sharp tool: with a one-character "secret" it removes every
occurrence of that character from the whole report.

Which is not hypothetical. A development machine had
``CODEBUDDY_API_KEY_HELPER_DISABLED=1`` — a boolean flag whose *name* contains
``KEY``. Every literal ``1`` in every report became ``[REDACTED]``, so
``PASS RET-01 ...`` arrived as ``PASS RET-0[REDACTED] ...``, the case parser's
``RET-\\d+`` no longer matched, and **7 of 15 passing cases silently vanished**.
The evaluation reported "expected 15 cases, parsed 8" and the retrieval quality
was perfect throughout.

Six slices had been written off as "a pre-existing C1 problem, not my line".
It was a one-line defect in the harness, and it was hiding a passing gate.

These tests pin both halves of the trade-off: short values are not redacted
(because that is always lossy), and real secrets still are.
"""

from __future__ import annotations

import base64
import re
from urllib.parse import quote

from sora.evaluation import _redact


def _env(**values: str) -> dict[str, str]:
    return values


def test_a_boolean_flag_named_like_a_key_does_not_corrupt_the_report() -> None:
    """The regression that mattered: an enable/disable flag, not a credential."""

    line = "PASS  RET-01  当前称呼 expected=abc selected=name-current"
    out = _redact(line, _env(CODEBUDDY_API_KEY_HELPER_DISABLED="1"))
    assert out == line, "布尔开关不得让报告里每个 1 都变成 [REDACTED]"


def test_case_ids_survive_a_real_secret_elsewhere_in_the_same_environment() -> None:
    """A genuine secret is still removed; the ids around it are untouched."""

    secret = "sk-zautqcdabugnukhtcckffbwkvczcwhsdyqyrx"
    text = (
        "PASS  RET-11  x expected=sk-zautqcdabugnukhtcckffbwkvczcwhsdyqyrx\n"
        "PASS  RET-12  y selected=name-old"
    )
    out = _redact(text, _env(SORA_OPENAI_API_KEY=secret, SOME_FLAG="1"))
    assert secret not in out
    assert "[REDACTED]" in out
    assert "RET-11" in out and "RET-12" in out, "case id 不能被牵连"


def test_short_values_are_left_alone_and_the_reason_is_legible() -> None:
    for value in ("1", "0", "true", "ab", "on"):
        text = f"value={value} appears twice: {value} {value}"
        assert _redact(text, _env(FLAG_KEY=value)) == text, value


def test_real_secrets_are_still_redacted_in_every_encoding() -> None:
    secret = "lKpUjVEQPkNdMc59FD0DvOehyrlx8X"
    quoted = quote(secret, safe="")
    b64 = base64.b64encode(secret.encode("utf-8")).decode("ascii")
    url_b64 = base64.urlsafe_b64encode(secret.encode("utf-8")).decode("ascii")
    text = f"raw={secret} quoted={quoted} b64={b64} url={url_b64}"
    out = _redact(text, _env(OSS_ACCESS_KEY_SECRET=secret))
    for form in (secret, quoted, b64, url_b64):
        assert form not in out, form
    assert out.count("[REDACTED]") == 4


def test_only_secret_named_variables_are_considered() -> None:
    secret = "workspace-12345678"
    text = f"title={secret} harmless=shortflag"
    # No KEY/TOKEN/SECRET/PASSWORD in the name -> not redacted, by design.
    assert _redact(text, _env(MY_PROJECT_SLUG=secret)) == text
    assert "[REDACTED]" in _redact(text, _env(MY_PROJECT_TOKEN=secret))


def test_empty_values_are_skipped() -> None:
    text = "nothing to redact here"
    assert _redact(text, _env(EMPTY_KEY="")) == text


def test_the_case_parser_still_sees_every_case_after_redaction() -> None:
    """The end-to-end shape of the bug: parse what the harness would hand it.

    ``_parse_memory_quality_lines`` matches ``RET-\\d+``. A redactor that eats
    the digits makes a passing run look like a missing one, which is a failure
    that invents work rather than reporting it.
    """

    from sora.evaluation import _parse_memory_quality_lines

    lines = [f"PASS  RET-{i:02d}  用例{i} expected=abstain selected=abstain" for i in range(1, 16)]
    raw = "\n".join(lines)

    polluted = _redact(raw, _env(CODEBUDDY_API_KEY_HELPER_DISABLED="1", SORA_KEY="x" * 20))
    assert len(_parse_memory_quality_lines(polluted)) == 15, (
        "带污染环境解析必须仍是 15 条"
    )

    # And the guarantee is stated in terms of the parser, not the substring.
    assert len(re.findall(r"RET-\d+", polluted)) == 15
