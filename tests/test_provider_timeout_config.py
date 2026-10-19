"""One chat call must not die at 30 s, and the reason must be configurable (P-XX).

Measured 2026-10-19 on the user's real configuration:

* a direct cold call to the configured gateway got its first chunk after 13.28 s;
* a real packaged run failed after **30.87 s with zero chunks** and Core stored
  `model_provider_timeout` -- the adapter's 30 s default was simply too tight for
  this gateway, and nothing could configure it.

The fix has two halves: a longer, override-able timeout (`SORA_OPENAI_TIMEOUT_S`,
default 60 s, matching the gateway's own default deadline) and a UI sentence for the
failure (tests/test_chat_run_error_visible.py). This file pins the first half.

The timeout is resolved INSIDE the adapter on purpose: `build_model()` and the
capability registry both construct it, and a setting that depends on the construction
path is the kind of difference nobody finds twice.
"""

from __future__ import annotations

import pytest

from sora.ports.model import DEFAULT_MODEL_TIMEOUT_S, OpenAICompatibleModel, build_model

SETTINGS = {"api_key": "test-" + "key", "base_url": "http://127.0.0.1:9/v1", "model": "m"}


def test_the_default_is_sixty_seconds_and_named() -> None:
    """30 s was measured too tight; 60 s matches the gateway's own default deadline."""
    assert DEFAULT_MODEL_TIMEOUT_S == 60.0
    model = OpenAICompatibleModel(dict(SETTINGS))
    assert model._timeout_s == 60.0


def test_the_config_file_value_reaches_the_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    """The provider config file is how the user sets this without a terminal."""
    monkeypatch.delenv("SORA_OPENAI_TIMEOUT_S", raising=False)
    model = OpenAICompatibleModel({**SETTINGS, "timeout_s": "45"})
    assert model._timeout_s == 45.0


def test_the_environment_overrides_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SORA_OPENAI_TIMEOUT_S", "90")
    model = OpenAICompatibleModel(dict(SETTINGS))
    assert model._timeout_s == 90.0


@pytest.mark.parametrize("value", ["abc", "0", "-5", "1000", ""])
def test_a_bad_value_falls_back_instead_of_crashing(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """A hand-edited config file must not make every turn raise."""
    monkeypatch.delenv("SORA_OPENAI_TIMEOUT_S", raising=False)
    model = OpenAICompatibleModel({**SETTINGS, "timeout_s": value})
    assert model._timeout_s == DEFAULT_MODEL_TIMEOUT_S


def test_build_model_resolves_the_same_way(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both construction sites must agree -- that is the point of resolving in __init__."""
    monkeypatch.setenv("SORA_OPENAI_API_KEY", "test-" + "key")
    monkeypatch.setenv("SORA_OPENAI_TIMEOUT_S", "75")
    model = build_model("openai-compatible-default")
    assert isinstance(model, OpenAICompatibleModel)
    assert model._timeout_s == 75.0


def test_openai_settings_carries_the_optional_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    from sora.ports.model_profiles import openai_settings

    monkeypatch.setenv("SORA_OPENAI_API_KEY", "test-" + "key")
    monkeypatch.delenv("SORA_OPENAI_TIMEOUT_S", raising=False)
    settings = openai_settings()
    assert settings is not None and "timeout_s" not in settings, (
        "unset must not add a key: the three adapter-shaped keys are a contract"
    )
    monkeypatch.setenv("SORA_OPENAI_TIMEOUT_S", "45")
    settings = openai_settings()
    assert settings is not None and settings.get("timeout_s") == "45"
