"""The provider environment surface, declared once (B1: schema-driven config).

WHY THIS MODULE EXISTS
----------------------
A new provider variable used to have to be added in three hand-maintained
places, and the history of this list is the history of them drifting apart:

    PROVIDER_ENV_ALLOWLIST   13 -> 14 -> 18 -> 22 -> 36 -> 43 -> 44

    shell/src-tauri/src/core_process.rs   the allowlist the shell injects
    sora.config.is_provider_secret_name   which names are DPAPI-encrypted
    SettingsPanel.vue / ProviderConfig.vue  the form the user actually fills in

Two of those were silent-failure machines:

* A key missing from the Rust allowlist is **silently dropped at spawn**, so a
  hand-edited config works when Core is launched directly and does nothing when
  the shell launches it -- same file, different behaviour per launch path (the
  D3 incident, recorded in ``SORA_OMNI_REALTIME_*``'s comment).
* A key missing from the Vue form cannot be edited at all; it is not an error,
  the field simply is not there.

AstrBot solves the same problem with ``_conf_schema.json``: one JSON document
that is both validated and rendered into a form. We borrow the SHAPE -- one
declaration, consumed by every face -- and not the plugin runtime, the
arbitrary-expression conditional display, or "secret = UI mask only". Our
secrets are DPAPI-encrypted at rest, which is strictly stronger, so the
declaration only marks a field as secret; the encryption rule stays where it is.

WHAT THIS FILE IS NOT
---------------------
It is NOT the security boundary. The allowlist still decides what crosses into
the child process; this module is the single place that list is WRITTEN. The
generated Rust array and the generated TypeScript form are both derived from
``PROVIDER_ENV_FIELDS`` below, and ``tests/test_provider_env_schema.py``
fails if any face disagrees with it.

Adding a provider variable is therefore one edit here plus codegen, instead of
three claims that must be remembered together.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Literal

#: The form control a field renders as. Deliberately small: these are the
#: shapes the settings page actually has today. ``secret`` is a text input whose
#: value is encrypted at rest, not a separate widget.
Widget = Literal["text", "secret", "select", "switch", "number"]

#: Switch 字段读作「开」的拼写。Core 的三个开关解析器（config._truthy_env、
#: gateway/config.py 的 _TRUTHY_VALUES、ports/model_profiles.py 的
#: _TRUE_VALUES）接受同一组拼写；设置页把存量值归一到 "1"/"0" 时也从这里取。
#: tests/test_provider_env_schema.py 钉住这份声明与三个解析器一致。
SWITCH_TRUTHY_VALUES: tuple[str, ...] = ("1", "true", "yes", "on")

#: Switch 字段读作「关」的拼写。默认打开的开关（`SORA_ONEBOT_GROUP_REQUIRE_AT`）
#: 只有落到这一组才关：漏键、空串、写错的拼写都保持默认。反过来判会把一个错字读成
#: 「关掉这道过滤」，群里的每一条消息都进入对话。
SWITCH_FALSY_VALUES: tuple[str, ...] = ("0", "false", "no", "off")

#: 开关的「关」写进配置文件的取值。空串在合并层是「删除该键」，而缺键时 Core
#: 按各字段自己的默认值走——默认开的开关会被读回「开」，用户关掉再保存、重启，
#: 开关又亮着。写一个显式假值才让「关」真正存下来，判据也只有一条：这个键在文件里
#: 是什么值。
SWITCH_FALSE_VALUE: str = "0"


@dataclass(frozen=True, slots=True)
class VisibleWhen:
    """Show this field only while another field has one of ``values``.

    AstrBot's ``_conf_schema.json` supports "conditional display" as an arbitrary
    expression. That is the part this deliberately does NOT borrow: an
    expression language in a config file is a small interpreter with no tests,
    and it can read anything. What the settings page actually needs is the
    two-field version -- "these keys only matter when the profile is a gateway"
    -- and that is expressible as data:

        key    the other field's env name
        values the values of it that reveal this field

    The generator emits it, the form evaluates it, and
    ``tests/test_provider_env_schema.py` proves every reference points at a
    declared field whose options really contain the named value. That last check
    is what an expression could never give us: a condition that names a value
    the select can never produce hides the field FOREVER, silently.

    The predicate itself lives in the Vue form's ``isVisible``: a Python-side
    ``reveals()`` would be a second implementation with no caller (the
    generated TS ships data, and the browser is the only evaluator).
    """

    key: str
    values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ProviderEnvField:
    """One environment variable of the provider config surface.

    ``key`` is the env var name and the identity of the field: the Rust
    allowlist, the JSON config file, the IPC payload and the user's form all use
    this exact string, so there is no place for a second name to appear.
    """

    key: str
    #: Which settings-page group this belongs to. The group order below is the
    #: page order, so the declaration also owns layout -- it is the only thing
    #: that knows both halves.
    group: str
    label: str
    widget: Widget = "text"
    #: Rendered under the input. Empty means "say nothing", never "empty hint".
    hint: str = ""
    placeholder: str = ""
    #: Pre-filled value. The form shows it; the file does not have to carry it.
    default: str = ""
    #: Allowed values for ``select``. Empty for other widgets.
    options: tuple[tuple[str, str], ...] = ()
    #: True when the value is DPAPI-encrypted on write. NOT a UI mask: the Rust
    #: side still decides encryption from the name pattern, and this flag exists
    #: so the form can warn and so tests can assert the two agree.
    secret: bool = False
    #: Render this field only while another field has one of these values.
    #: Hiding is PRESENTATION ONLY -- a hidden field still carries its value on
    #: save, so switching profiles never wipes the other profile's settings.
    #: (The hand-written form behaved the same way: ``v-if`` hid the row, the
    #: ref kept the value, ``set()`` still sent it.)
    visible_when: VisibleWhen | None = None
    #: Why this variable exists, for the slice doc and for a reader of the list.
    #: Not shown in the UI (the user gets ``hint``).
    note: str = dataclass_field(default="")


#: Settings-page group order. A key's group must be one of these.
PROVIDER_ENV_GROUPS: tuple[str, ...] = (
    "对话",
    "语音",
    "感知",
    "记忆向量",
    "渠道",
    "预算",
)

_MAIN = "对话"
_VOICE = "语音"
_SENSE = "感知"
_MEMORY = "记忆向量"
_CHANNEL = "渠道"
_BUDGET = "预算"

#: The two profile selects own all the conditionals on this page: a gateway's
#: keys mean nothing under the offline profile, and showing them anyway is how
#: a person ends up typing a key that is never used. The old hand-written form
#: hid them the same way; that behaviour was lost when the form became
#: generated, and these bring it back as declarative data.
OPENAI_PROFILE = VisibleWhen(key="SORA_MODEL_PROFILE", values=("openai-compatible-default",))
OMNI_PROFILE = VisibleWhen(key="SORA_MODEL_PROFILE", values=("omni-compatible",))
TTS_PROFILE = VisibleWhen(key="SORA_VOICE_PROFILE", values=("mimo-tts-template",))
#: SORA_VISION_PROFILE 的取值闭词汇，单一声明：disabled 是零 Provider 默认，
#: openai-compatible 指任何接受 OpenAI 图像消息的网关。视觉端口
#: （sora.ports.vision）与 see 槽的 face 都从这里取值。
VISION_PROFILE_VALUES: tuple[str, ...] = ("disabled", "openai-compatible")
VISION_PROFILE_ENABLED: tuple[str, ...] = VISION_PROFILE_VALUES[1:]
VISION_PROFILE = VisibleWhen(key="SORA_VISION_PROFILE", values=VISION_PROFILE_ENABLED)


PROVIDER_ENV_FIELDS: tuple[ProviderEnvField, ...] = (
    # --- 对话：文本网关与档位 ---
    ProviderEnvField(
        key="SORA_MODEL_PROFILE",
        group=_MAIN,
        label="对话档位",
        widget="select",
        options=(
            ("offline-v1", "离线（不连接任何 Provider）"),
            ("openai-compatible-default", "OpenAI 兼容网关"),
            ("omni-compatible", "Omni 语音模型"),
            ("pydantic-ai-test", "测试用"),
        ),
        default="offline-v1",
        hint="离线档位永远不会建立连接；选择一个网关档位才会使用下面的地址与密钥。",
        note="Zero-provider default (ADR-09): offline must stay reachable and first.",
    ),
    ProviderEnvField(
        key="SORA_OPENAI_BASE_URL",
        group=_MAIN,
        label="网关地址",
        placeholder="https://gateway.example.com/v1",
        visible_when=OPENAI_PROFILE,
        note="OpenAI-compatible base URL; plain http is only allowed for loopback.",
    ),
    ProviderEnvField(
        key="SORA_OPENAI_MODEL",
        group=_MAIN,
        label="模型名称",
        placeholder="model-name",
        visible_when=OPENAI_PROFILE,
    ),
    ProviderEnvField(
        key="SORA_OPENAI_API_KEY",
        group=_MAIN,
        label="API Key",
        widget="secret",
        secret=True,
        visible_when=OPENAI_PROFILE,
        hint="以 Windows 当前用户加密后保存，不会写进数据库、日志或 IPC。",
    ),
    ProviderEnvField(
        key="SORA_OPENAI_DISABLE_THINKING",
        group=_MAIN,
        label="关闭思考链",
        widget="switch",
        visible_when=OPENAI_PROFILE,
        hint="思考型网关把思维链算进输出且不受上限约束；仅受控调用会带上这个开关。",
        note="Thinking providers bill CoT inside completion_tokens unbounded by max_tokens.",
    ),
    ProviderEnvField(
        key="SORA_OPENAI_TIMEOUT_S",
        group=_MAIN,
        label="单次读取超时（秒）",
        widget="number",
        visible_when=OPENAI_PROFILE,
        placeholder="60",
        hint="留空使用默认值。",
        note="Measured 2026-10-19: the gateway sometimes sends nothing for >30 s.",
    ),
    # --- 语音 ---
    ProviderEnvField(
        key="SORA_VOICE_PROFILE",
        group=_VOICE,
        label="朗读档位",
        widget="select",
        options=(("disabled", "不朗读"), ("mimo-tts-template", "MiMo TTS")),
        default="disabled",
        hint="未配置的档位不会发出任何语音请求。",
    ),
    ProviderEnvField(
        key="SORA_MIMO_API_KEY",
        group=_VOICE,
        label="MiMo API Key",
        widget="secret",
        secret=True,
        visible_when=TTS_PROFILE,
    ),
    ProviderEnvField(
        key="SORA_MIMO_BASE_URL",
        group=_VOICE,
        label="MiMo 地址",
        placeholder="https://…",
        visible_when=TTS_PROFILE,
    ),
    ProviderEnvField(
        key="SORA_MIMO_TTS_MODEL",
        group=_VOICE,
        label="TTS 模型",
        visible_when=TTS_PROFILE,
    ),
    ProviderEnvField(
        key="SORA_MIMO_TTS_VOICE", group=_VOICE, label="音色", visible_when=TTS_PROFILE
    ),
    ProviderEnvField(
        key="SORA_MIMO_TTS_FORMAT",
        group=_VOICE,
        label="音频格式",
        placeholder="wav",
        visible_when=TTS_PROFILE,
    ),
    # Omni voice model: chat-audio stage 1. Only the Omni profile routes here.
    ProviderEnvField(
        key="SORA_OMNI_BASE_URL", group=_VOICE, label="Omni 地址", visible_when=OMNI_PROFILE
    ),
    ProviderEnvField(
        key="SORA_OMNI_MODEL", group=_VOICE, label="Omni 模型", visible_when=OMNI_PROFILE
    ),
    ProviderEnvField(
        key="SORA_OMNI_API_KEY",
        group=_VOICE,
        label="Omni API Key",
        widget="secret",
        secret=True,
        visible_when=OMNI_PROFILE,
    ),
    ProviderEnvField(
        key="SORA_OMNI_VOICE", group=_VOICE, label="Omni 音色", visible_when=OMNI_PROFILE
    ),
    ProviderEnvField(
        key="SORA_OMNI_FORMAT", group=_VOICE, label="Omni 音频格式", visible_when=OMNI_PROFILE
    ),
    # Omni realtime session: stage 2.
    ProviderEnvField(key="SORA_OMNI_REALTIME_BASE_URL", group=_VOICE, label="实时对话地址"),
    ProviderEnvField(key="SORA_OMNI_REALTIME_MODEL", group=_VOICE, label="实时对话模型"),
    ProviderEnvField(
        key="SORA_OMNI_REALTIME_API_KEY",
        group=_VOICE,
        label="实时对话 API Key",
        widget="secret",
        secret=True,
        note=(
            "Missing from the allowlist once made a hand-edited config work only "
            "on a direct launch (D3)."
        ),
    ),
    ProviderEnvField(key="SORA_OMNI_REALTIME_VOICE", group=_VOICE, label="实时对话音色"),
    ProviderEnvField(
        key="SORA_OMNI_REALTIME_INSTRUCTIONS",
        group=_VOICE,
        label="实时对话指令",
        widget="text",
    ),
    # --- 感知：ASR ---
    ProviderEnvField(key="SORA_ASR_BASE_URL", group=_SENSE, label="ASR 地址"),
    ProviderEnvField(key="SORA_ASR_MODEL", group=_SENSE, label="ASR 模型"),
    ProviderEnvField(
        key="SORA_ASR_API_KEY",
        group=_SENSE,
        label="ASR API Key",
        widget="secret",
        secret=True,
    ),
    ProviderEnvField(key="SORA_ASR_LANGUAGE", group=_SENSE, label="识别语言", placeholder="zh"),
    # --- 感知：视觉（对方发来的图片） ---
    ProviderEnvField(
        key="SORA_VISION_PROFILE",
        group=_SENSE,
        label="看图档位",
        widget="select",
        options=(("disabled", "不看图"), ("openai-compatible", "OpenAI 兼容视觉模型")),
        default="disabled",
        hint="未配置的档位不会把图片发往任何网关；带图片的消息会告诉她「看不到内容」。",
        note="Zero-provider default: disabled must stay first and never connect.",
    ),
    ProviderEnvField(
        key="SORA_VISION_BASE_URL",
        group=_SENSE,
        label="视觉网关地址",
        placeholder="https://gateway.example.com/v1",
        visible_when=VISION_PROFILE,
        note="Plain http is only allowed for loopback, same rule as the chat gateway.",
    ),
    ProviderEnvField(
        key="SORA_VISION_MODEL",
        group=_SENSE,
        label="视觉模型",
        placeholder="gpt-4o-mini",
        visible_when=VISION_PROFILE,
    ),
    ProviderEnvField(
        key="SORA_VISION_API_KEY",
        group=_SENSE,
        label="视觉 API Key",
        widget="secret",
        secret=True,
        visible_when=VISION_PROFILE,
        hint="以 Windows 当前用户加密后保存，不会写进数据库、日志或 IPC。",
    ),
    # --- 记忆向量 ---
    ProviderEnvField(key="SORA_EMBEDDING_BASE_URL", group=_MEMORY, label="向量服务地址"),
    ProviderEnvField(key="SORA_EMBEDDING_MODEL", group=_MEMORY, label="向量模型"),
    ProviderEnvField(
        key="SORA_EMBEDDING_API_KEY",
        group=_MEMORY,
        label="向量 API Key",
        widget="secret",
        secret=True,
    ),
    ProviderEnvField(
        key="SORA_RERANK_MODEL",
        group=_MEMORY,
        label="重排模型",
        note=(
            "Eval-script-only today (provider retrieval eval); allowlisted so a "
            "hand-edited file survives settings-page saves."
        ),
    ),
    # --- 渠道：OBS 播出（默认关，填了口令才连） ---
    ProviderEnvField(
        key="SORA_OBS_URL",
        group=_CHANNEL,
        label="OBS WebSocket 地址",
        placeholder="ws://127.0.0.1:4455",
        hint="留空即用 ws://127.0.0.1:4455。只接受本机地址。",
        note="Non-loopback URLs are refused: that password controls the broadcast.",
    ),
    ProviderEnvField(
        key="SORA_OBS_PASSWORD",
        group=_CHANNEL,
        label="OBS WebSocket 密码",
        widget="secret",
        secret=True,
        hint="在 OBS 的 工具 → WebSocket 服务器设置 里能看到。",
        note=(
            "Default off: without this the ObsController is never built, so nothing "
            "connects. Missing from the allowlist once made a hand-edited config work "
            "only on a direct launch."
        ),
    ),
    # --- 渠道：SnowLuma / OneBot v11 反向 WebSocket（默认关） ---
    ProviderEnvField(
        key="SORA_ONEBOT_ENABLED",
        group=_CHANNEL,
        label="启用 SnowLuma / OneBot",
        widget="switch",
        hint=(
            "打开后 Core 在网关上监听 /onebot/ws；SnowLuma 的 wsClient 连过来即可，"
            "QQ 协议由 SnowLuma 负责。"
        ),
        note="Default off: no OneBot listener is opened without an explicit enable.",
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_TOKEN",
        group=_CHANNEL,
        label="OneBot 接入 Token",
        widget="secret",
        secret=True,
        hint=(
            "填在 SnowLuma 的 onebot.json 里对应 wsClient 的 accessToken；"
            "以 DPAPI 当前用户加密保存，不进 URL、日志或 IPC。"
        ),
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_ACCOUNT_ID",
        group=_CHANNEL,
        label="OneBot 账号标识",
        placeholder="onebot",
        hint="同一台机器上跑多个 SnowLuma 实例时用它区分 claim 的账号维度。",
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_GROUP_ENABLED",
        group=_CHANNEL,
        label="群聊开关",
        widget="switch",
        default="1",
        hint="关掉后群里任何消息（含 @ 她）都不进入对话，私聊不受影响；默认开。",
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_GROUP_REQUIRE_AT",
        group=_CHANNEL,
        label="群消息须 @ 她",
        widget="switch",
        default="1",
        hint="打开时群里没提到她的消息不进 Core；关掉则群里每句话都会进入对话。",
        note=(
            "Default on: a group event without an at segment for self_id "
            "is counted, not dispatched."
        ),
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_PROACTIVE",
        group=_CHANNEL,
        label="把主动开口发到 QQ",
        widget="switch",
        hint=(
            "打开后她主动找你的话会发给这条连接上最近一次私聊的 QQ 号；"
            "默认关，不打开就不会往 QQ 发任何主动消息。"
        ),
        note=(
            "Default off: proactive lines go only to the last private "
            "sender on a live connection."
        ),
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_PROACTIVE_GROUP_ID",
        group=_CHANNEL,
        label="主动开口也发到群",
        hint=(
            "填 QQ 群号后，她主动开口的那句话会同时发到这个群；"
            "留空则只发最近一次私聊的 QQ 号。"
        ),
        note=(
            "Empty keeps proactive delivery private; a malformed group id "
            "is a visible config error."
        ),
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_ALLOWED_SENDERS",
        group=_CHANNEL,
        label="允许的 QQ 号",
        hint="逗号分隔的 QQ 号；留空表示接受这条连接上的所有发送者（连接本身已由 Token 把关）。",
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_OWNER_ID",
        group=_CHANNEL,
        label="主人的 QQ 号",
        hint=(
            "填你自己的 QQ 号（多个用逗号分隔）。只有这些号的私聊算你本人：用你的称呼、读"
            "写你的记忆、收主动开口；别人私聊她当普通朋友，单独记忆。留空则所有私聊都按你本人处理。"
        ),
        note=(
            "Empty keeps every private sender treated as the owner; a malformed "
            "number is a visible config error, never a silent fallback."
        ),
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_GROUP_CHATTER",
        group=_CHANNEL,
        label="群里自己接话（水群）",
        widget="switch",
        hint=(
            "打开后，群里聊够若干条她会自己插一句；聊得越多插得越勤，"
            "@ 她或喊她名字仍然即时回复。默认关。"
        ),
        note=(
            "Default off: unmentioned group lines only feed the audience pool."
        ),
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_GROUP_CHATTER_LEVEL",
        group=_CHANNEL,
        label="水群活跃度档位",
        placeholder="normal",
        hint="quiet / normal / active 三档：潜水、正常、活跃；控制节奏与触发条数，默认 normal。",
    ),

    ProviderEnvField(
        key="SORA_ONEBOT_GROUP_WAKE_WORDS",
        group=_CHANNEL,
        label="群里的唤醒词",
        placeholder="早空",
        hint="群里说到这些词（逗号分隔）就算叫她，立即回应、不受水群节流；默认「早空」。",
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_GROUP_CHATTER_MIN_MESSAGES",
        group=_CHANNEL,
        label="水群触发条数下限（已废弃，仅兼容旧配置）",
        placeholder="6",
        hint="每群自上次插话起累计够这么多条消息才考虑插一句；默认 6。",
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_GROUP_CHATTER_MAX_MESSAGES",
        group=_CHANNEL,
        label="水群触发条数上限（已废弃，仅兼容旧配置）",
        placeholder="14",
        hint="每次插完在上下限之间重新随机下一个触发条数；默认 14。",
    ),
    ProviderEnvField(
        key="SORA_ONEBOT_GROUP_CHATTER_MIN_GAP_S",
        group=_CHANNEL,
        label="水群最小间隔（秒）（已废弃，仅兼容旧配置）",
        placeholder="20",
        hint="同群两次插话至少隔这么多秒，防止高频群刷屏；默认 20。",
    ),
    # --- 预算（F1） ---
    ProviderEnvField(
        key="SORA_CHAT_BUDGET_REQUESTS",
        group=_BUDGET,
        label="每日请求上限",
        widget="number",
    ),
    ProviderEnvField(
        key="SORA_CHAT_BUDGET_INPUT_TOKENS",
        group=_BUDGET,
        label="每日输入 token 上限",
        widget="number",
    ),
    ProviderEnvField(
        key="SORA_CHAT_BUDGET_OUTPUT_TOKENS",
        group=_BUDGET,
        label="每日输出 token 上限",
        widget="number",
    ),
    # --- 决策模型（System One）：始终可选，未配置即 disabled ---
    ProviderEnvField(
        key="SORA_DECISION_PROFILE",
        group=_MAIN,
        label="决策模型档位",
        placeholder="disabled",
    ),
    ProviderEnvField(key="SORA_CLEF_ACCOUNT_ID", group=_MAIN, label="Clef 账号 ID"),
    ProviderEnvField(
        key="SORA_CLEF_MODEL", group=_MAIN, label="Clef 模型", placeholder="clef-flash"
    ),
    ProviderEnvField(
        key="SORA_CLEF_API_TOKEN",
        group=_MAIN,
        label="Clef Token",
        widget="secret",
        secret=True,
    ),
)


def allowlisted_keys() -> tuple[str, ...]:
    """Every key the shell may inject, in declaration order.

    This is the ONE source of ``PROVIDER_ENV_ALLOWLIST`` on the Rust side and of
    the form on the Vue side. Order is preserved rather than sorted: the page
    reads in this order, and a sorted list would make the form's layout depend
    on the alphabet.
    """

    return tuple(field.key for field in PROVIDER_ENV_FIELDS)


def declared_groups() -> tuple[str, ...]:
    """Group names that actually carry a field, in page order."""

    used = {field.group for field in PROVIDER_ENV_FIELDS}
    return tuple(group for group in PROVIDER_ENV_GROUPS if group in used)


def fields_in_group(group: str) -> tuple[ProviderEnvField, ...]:
    return tuple(field for field in PROVIDER_ENV_FIELDS if field.group == group)


def duplicate_keys() -> tuple[str, ...]:
    """Keys declared more than once. The generator refuses to emit when non-empty:
    two entries for one key would leak two form rows for one value."""

    seen: set[str] = set()
    dupes: list[str] = []
    for entry in PROVIDER_ENV_FIELDS:
        if entry.key in seen and entry.key not in dupes:
            dupes.append(entry.key)
        seen.add(entry.key)
    return tuple(dupes)


def unknown_groups() -> tuple[str, ...]:
    """Groups used by a field but missing from PROVIDER_ENV_GROUPS."""

    return tuple(
        sorted({field.group for field in PROVIDER_ENV_FIELDS} - set(PROVIDER_ENV_GROUPS))
    )

#: 名字规则（is_provider_secret_name 的 KEY/TOKEN/SECRET/PASSWORD 子串）会
#: 包上 DPAPI 但声明里**没有**标 secret 的键。加密它们无害（两个读面都按
#: blob 往返），规则本身刻意不收窄——收窄会让真正要保护的键失去覆盖。
#: 列在这里，让一个「没标 flag 的凭据」不能躲在「规则已经顺带加密了它」
#: 后面。测试与生成器共用这一份声明。
DECLARED_ENCRYPTED_BUT_NOT_SECRET: frozenset[str] = frozenset(
    {
        "SORA_CHAT_BUDGET_INPUT_TOKENS",  # a count, not a credential
        "SORA_CHAT_BUDGET_OUTPUT_TOKENS",
    }
)
