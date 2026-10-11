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

Slot semantics (model-face-routing §2): ``speaker`` is the only replacement
group (one ConversationModel per turn, chosen by SORA_MODEL_PROFILE); the
other slots are independent and combine freely. ``profile_values`` for the
speaker faces mirror ``build_model``'s switch exactly, and the empty-string
arm encodes "switch unset" -- which routes to chat-offline, matching the
runtime default. Voice/TTS faces gate on their own profile switch the same
way so a fully keyed machine with TTS switched off reports
profile_not_active instead of "available".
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
        slot="speaker",
        profile_key="SORA_MODEL_PROFILE",
        profile_values=("openai-compatible-default",),
        settings_keys=(
            "SORA_MODEL_PROFILE",
            "SORA_OPENAI_API_KEY",
            "SORA_OPENAI_BASE_URL",
            "SORA_OPENAI_MODEL",
        ),
        optional_settings_keys=("SORA_OPENAI_DISABLE_THINKING",),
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
        slot="speaker",
        profile_key="SORA_MODEL_PROFILE",
        profile_values=("omni-compatible",),
        settings_keys=(
            "SORA_MODEL_PROFILE",
            "SORA_OMNI_API_KEY",
            "SORA_OMNI_BASE_URL",
            "SORA_OMNI_MODEL",
        ),
        optional_settings_keys=("SORA_OMNI_VOICE", "SORA_OMNI_FORMAT"),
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
        slot="call",
        settings_keys=(
            "SORA_OMNI_REALTIME_API_KEY",
            "SORA_OMNI_REALTIME_BASE_URL",
            "SORA_OMNI_REALTIME_MODEL",
        ),
        optional_settings_keys=(
            "SORA_OMNI_REALTIME_VOICE",
            "SORA_OMNI_REALTIME_INSTRUCTIONS",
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
        slot="voice_out",
        profile_key="SORA_VOICE_PROFILE",
        profile_values=("mimo-tts-template",),
        settings_keys=(
            "SORA_VOICE_PROFILE",
            "SORA_MIMO_API_KEY",
        ),
        optional_settings_keys=(
            "SORA_MIMO_BASE_URL",
            "SORA_MIMO_TTS_MODEL",
            "SORA_MIMO_TTS_VOICE",
            "SORA_MIMO_TTS_FORMAT",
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
        slot="decide",
        profile_key="SORA_DECISION_PROFILE",
        # decision_settings_from_env treats unset ("") and "disabled" the
        # same; mirror that pair so the catalog matches the runtime gate.
        profile_values=("clef",),
        settings_keys=(
            "SORA_CLEF_ACCOUNT_ID",
            "SORA_CLEF_API_TOKEN",
        ),
        optional_settings_keys=("SORA_CLEF_MODEL",),
    )
)

faces.register(
    FaceSpec(
        face_id="asr-openai",
        family="openai_asr",
        description="语音转写（OpenAI 兼容 /audio/transcriptions）",
        modalities_out=("text",),
        capabilities={"stream": False},
        context_projection="none",
        ledger_modality="text",
        slot="perceive",
        settings_keys=(
            "SORA_ASR_API_KEY",
            "SORA_ASR_BASE_URL",
            "SORA_ASR_MODEL",
        ),
        optional_settings_keys=("SORA_ASR_LANGUAGE",),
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
        slot="speaker",
        # The fallback candidate: no profile gate at all. An unset switch
        # routes here (no other face matches ""), and a selected-but-unkeyed
        # profile falls through the candidates onto it -- the zero-provider
        # rule keeps the app alive either way. Sitting LAST in SLOTS means a
        # keyed+selected gateway always wins.
        settings_keys=(),
    )
)
