"""前端 lint 契约的**类型感知层**（shell/eslint.config.mjs）。

语法层的 ESLint 看不见「这个 String() 会打印 [object Object]」或「这个 promise 没人接」；
`recommendedTypeChecked` 才看得见。这个文件钉住三件事：

1. 配置确实开了类型感知（不是 `recommended`）；
2. 已知误报的规则被显式关掉，且关掉的理由写在配置里；
3. 被它抓出来的两个真实修复还在（payloadText / setInterval 的 void）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"


def _read(relative: str) -> str:
    return (SHELL / relative).read_text(encoding="utf-8")


def test_the_config_lints_with_type_information() -> None:
    config = _read("eslint.config.mjs")
    assert "vueTsConfigs.recommendedTypeChecked" in config, (
        "the shell contract is type-aware; downgrading to `recommended` silently loses"
        " no-floating-promises, no-base-to-string and restrict-template-expressions"
    )
    assert "vueTsConfigs.recommended," not in config


def test_the_known_false_positive_is_disabled_with_its_reason() -> None:
    """`no-unnecessary-type-assertion` is a false positive on `.vue` props.

    ESLint resolves a `.vue` import through the `DefineComponent<{}, {}, any>` shim,
    so a typed prop arrives as `any` and the assertion looks redundant; vue-tsc
    resolves the real SFC types and rejected the autofixed version with 13 errors.
    """

    config = _read("eslint.config.mjs")
    assert '"@typescript-eslint/no-unnecessary-type-assertion": "off"' in config
    assert "vue-tsc" in config, "the reason must name the checker that disagrees"


def test_the_payload_text_helper_replaces_bare_stringification() -> None:
    helper = _read("src/lib/payloadText.ts")
    assert "export function payloadText" in helper
    assert 'typeof value === "string"' in helper

    companion = _read("src/composables/useCompanion.ts")
    assert 'String(p.text' not in companion
    assert 'String(p.content' not in companion
    assert 'String(payload.transcript' not in companion
    assert "payloadText(p.text)" in companion


def test_the_poll_timer_does_not_leave_a_floating_promise() -> None:
    companion = _read("src/composables/useCompanion.ts")
    assert "setInterval(refresh," not in companion, (
        "an async callback in setInterval returns a promise nobody can await;"
        " a rejection inside it is an unhandled rejection, not the banner"
    )
    assert "setInterval(() => { void refresh(); }, 2500)" in companion


def test_the_unknown_cause_is_not_stringified_to_object_object() -> None:
    helper = _read("src/lib/userFacingError.ts")
    assert "function describeUnknownCause" in helper
    assert "JSON.stringify(cause)" in helper
