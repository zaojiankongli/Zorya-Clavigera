"""规格 §5：主动能力、语音、屏幕分享等可独立开关，不要求把所有感知同时打开。"""

from __future__ import annotations

from sora.application.audience_speaker import audience_policy_from_env
from sora.application.cadence import COMPANION, STAGE, policy_from_env
from sora.application.perception import perception_enabled
from sora.ports.voice import voice_profile_from_env

SWITCHES = (
    "SORA_PERCEPTION",
    "SORA_AUDIENCE",
    "SORA_CADENCE",
    "SORA_VOICE_PROFILE",
    "SORA_AUTONOMY_ENABLED",
)


def test_each_switch_reads_only_its_own_variable(monkeypatch) -> None:
    """打开一个开关不该顺手打开另一个。"""

    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)

    baseline = (
        perception_enabled(),
        audience_policy_from_env(),
        policy_from_env(),
        voice_profile_from_env(),
    )
    assert baseline[0] is False
    assert baseline[1] is None
    assert baseline[2] is COMPANION
    assert baseline[3] == "disabled"

    monkeypatch.setenv("SORA_PERCEPTION", "1")
    after = (
        perception_enabled(),
        audience_policy_from_env(),
        policy_from_env(),
        voice_profile_from_env(),
    )
    assert after[0] is True
    assert after[1] is baseline[1]
    assert after[2] is baseline[2]
    assert after[3] == baseline[3]


def test_opening_the_audience_channel_does_not_open_perception(monkeypatch) -> None:
    monkeypatch.delenv("SORA_PERCEPTION", raising=False)
    monkeypatch.setenv("SORA_AUDIENCE", "answer")
    assert audience_policy_from_env() is not None
    assert perception_enabled() is False


def test_the_stage_cadence_does_not_turn_the_voice_on(monkeypatch) -> None:
    monkeypatch.delenv("SORA_VOICE_PROFILE", raising=False)
    monkeypatch.setenv("SORA_CADENCE", "stage")
    assert policy_from_env() is STAGE
    assert voice_profile_from_env() == "disabled"


def test_an_unknown_value_keeps_each_switch_closed(monkeypatch) -> None:
    monkeypatch.setenv("SORA_PERCEPTION", "yes please")
    monkeypatch.setenv("SORA_AUDIENCE", "on")
    monkeypatch.setenv("SORA_CADENCE", "live")
    assert perception_enabled() is False
    assert audience_policy_from_env() is None
    assert policy_from_env() is COMPANION
