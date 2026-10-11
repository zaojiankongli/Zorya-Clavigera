"""Built-in model faces, declared by registration at module top level.

This module is the Sora face equivalent of a Hermes ``tools/*.py`` file: the
top-level ``faces.register(...)`` calls ARE the registration procedure --
``discover_capabilities()`` imports this module because its AST shows those
calls, and there is no central list anywhere to keep in sync.

Specs are pure data: no adapter imports here, no network stacks. Families
bind builders in ``sora.capability.assembly`` (import-time of the app, not
of this module), which keeps face discovery cheap and side-effect-free.

check_fn discipline (plan §8.3): the environment half is local key presence
(pure, instant); the connectivity half lives in the family probe and only
runs when the environment half passes and a probe was composed at assembly.
Faces without probes are available whenever configured -- offline faces
(disabled TTS, offline model) never needed the network anyway.
"""

from __future__ import annotations

from sora.capability.faces.registry import FaceSpec, faces

faces.register(
    FaceSpec(
        face_id="chat-openai",
        family="openai_chat",
        description="文本对话（OpenAI 兼容网关）",
        modalities_out=("text",),
        capabilities={"stream": True, "tools": True},
        context_projection="full",
        ledger_modality="text",
        settings_keys=(
            "SORA_MODEL_PROFILE",
            "SORA_OPENAI_API_KEY",
            "SORA_OPENAI_BASE_URL",
            "SORA_OPENAI_MODEL",
        ),
    )
)

faces.register(
    FaceSpec(
        face_id="omni-chat",
        family="omni_chat",
        description="Omni 语音对话（chat audio，语音进语音出）",
        modalities_out=("text", "audio"),
        capabilities={"stream": True, "tools": False, "audio_out": True},
        context_projection="full",
        ledger_modality="voice",
        settings_keys=(
            "SORA_MODEL_PROFILE",
            "SORA_OMNI_API_KEY",
            "SORA_OMNI_BASE_URL",
            "SORA_OMNI_MODEL",
            "SORA_OMNI_VOICE",
        ),
    )
)

faces.register(
    FaceSpec(
        face_id="omni-realtime",
        family="realtime",
        description="Omni Realtime 语音会话（WS 全双工，原生打断）",
        modalities_out=("text", "audio"),
        capabilities={"stream": True, "tools": False, "interruption": True},
        context_projection="instructions_snapshot",
        ledger_modality="call",
        settings_keys=(
            "SORA_OMNI_REALTIME_API_KEY",
            "SORA_OMNI_REALTIME_BASE_URL",
            "SORA_OMNI_REALTIME_MODEL",
            "SORA_OMNI_REALTIME_VOICE",
        ),
    )
)

faces.register(
    FaceSpec(
        face_id="tts-mimo",
        family="mimo_tts",
        description="MiMo TTS（链式语音合成）",
        modalities_out=("audio",),
        capabilities={"stream": False},
        context_projection="style_line",
        ledger_modality="voice",
        settings_keys=(
            "SORA_VOICE_PROFILE",
            "SORA_MIMO_API_KEY",
            "SORA_MIMO_BASE_URL",
        ),
    )
)

faces.register(
    FaceSpec(
        face_id="decision-clef",
        family="clef",
        description="System One 决策模型（Cloudflare Clef）",
        modalities_out=("text",),
        capabilities={"calibrated_probs": True},
        context_projection="none",
        ledger_modality="text",
        settings_keys=(
            "SORA_DECISION_PROFILE",
            "SORA_CLEF_ACCOUNT_ID",
            "SORA_CLEF_API_TOKEN",
            "SORA_CLEF_MODEL",
        ),
    )
)

faces.register(
    FaceSpec(
        face_id="chat-offline",
        family="offline",
        description="离线确定性模型（零网络）",
        modalities_out=("text",),
        capabilities={"stream": True, "tools": False},
        context_projection="full",
        ledger_modality="text",
        settings_keys=(),
    )
)
