"""视觉端口：把「对方发来的图片」变成一句模型读得懂的话。

零 Provider 默认（ADR-09）：`disabled` 档位不建立任何连接，`build_vision`
在没有配置时返回它。运行时的装配入口是 `resolve_face("see")`（能力目录里的
`vision-openai` 面）；`build_vision` 留给离线脚本与测试，与 `build_synthesizer`
同一套用法。

与 TTS 同一套纪律：调用方拿到的是一个端口对象，未配置时端口本身就会拒绝，
不会出现「以为配了其实没连」的中间状态。
"""

from __future__ import annotations

import base64
import os
from typing import Any, Protocol

from sora.config import provider_env_file_settings
from sora.provider_env import VISION_PROFILE_ENABLED

#: 一张图最多多大（解码后字节）。超出的图不发往网关：一个 8 MiB 的请求
#: 既慢又可能被拒绝，而消息体已经限过一次，这里限的是「发出去的那一份」。
MAX_IMAGE_BYTES = 4 * 1024 * 1024

#: 一次最多描述几张。与入站附件上限一致，避免一条消息触发多次付费调用。
MAX_IMAGES_PER_CALL = 4

#: 一次调用的聚合字节上限（解码后）。4 MiB 单图 base64 后约 5.3 MiB，
#: 四张的完整请求体可能超过 20 MiB——单图上限不约束总和。
MAX_CALL_BYTES = 12 * 1024 * 1024


class VisionClient(Protocol):
    profile_id: str

    async def describe(self, *, images: list[tuple[bytes, str]], prompt: str) -> str: ...


class DisabledVision:
    """零 Provider 默认：不连接、不假装。"""

    profile_id = "disabled"

    async def describe(self, *, images: list[tuple[bytes, str]], prompt: str) -> str:
        raise RuntimeError("vision_disabled: no provider configured")


class OpenAICompatibleVision:
    """OpenAI 兼容的视觉调用：chat/completions + image_url data URL。"""

    profile_id = "openai-compatible"

    def __init__(
        self,
        settings: dict[str, str],
        *,
        timeout_s: float = 30.0,
        transport: Any = None,
    ) -> None:
        self._settings = settings
        self._timeout_s = timeout_s
        self._transport = transport

    async def describe(self, *, images: list[tuple[bytes, str]], prompt: str) -> str:
        if not images:
            raise RuntimeError("vision_empty_images")
        # 张数超限与字节超限同一条纪律：以具名错误拒绝整次调用。静默丢掉
        # 尾部的图，调用方拿到一段看起来完整的描述，而其中几张根本没进模型。
        if len(images) > MAX_IMAGES_PER_CALL:
            raise RuntimeError("vision_too_many_images")
        selected = images
        total = 0
        for data, _media_type in selected:
            if len(data) > MAX_IMAGE_BYTES:
                raise RuntimeError("vision_image_too_large")
            total += len(data)
        # 聚合上限：单图 4 MiB × 4 张 base64 后约 21 MiB 的请求体，与
        # media_fetch.MAX_MEDIA_BYTES（8 MiB 单附件）不在同一量级；一条
        # 多图消息不该把网关打超时。聚合超限以具名错误拒绝整次调用，
        # 静默截断（丢掉第 N 张之后的图）会让「她看到的」与「对方发的」
        # 无从对账。
        if total > MAX_CALL_BYTES:
            raise RuntimeError("vision_call_too_large")
        parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for data, media_type in selected:
            encoded = base64.b64encode(data).decode("ascii")
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{media_type};base64,{encoded}"},
                }
            )
        payload = {
            "model": self._settings["model"],
            "messages": [{"role": "user", "content": parts}],
        }
        headers = {
            "Authorization": f"Bearer {self._settings['api_key']}",
            "Content-Type": "application/json",
        }
        url = self._settings["base_url"].rstrip("/") + "/chat/completions"

        import httpx

        # trust_env=False：与 media_fetch/recognizer 同一纪律。
        client_kwargs: dict[str, Any] = {"timeout": self._timeout_s, "trust_env": False}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                response = await client.post(url, json=payload, headers=headers)
        except Exception as exc:  # noqa: BLE001 - 网络失败只有名字能出边界
            raise RuntimeError(f"vision_connect_error: {type(exc).__name__}") from exc
        if response.status_code >= 400:
            raise RuntimeError(f"vision_gateway_error {response.status_code}")
        try:
            body = response.json()
        except ValueError as exc:
            raise RuntimeError("vision_protocol_error") from exc
        # 与 ports/model.py 的流式解析同一纪律：先 isinstance 再 .get，
        # 形状不对的返回体以具名错误码出边界，不带响应体内容。
        if not isinstance(body, dict):
            raise RuntimeError("vision_protocol_error")
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise RuntimeError("vision_protocol_error")
        message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            # 有的网关把回复分段；只取文本段。
            content = "".join(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            )
        # 只有 str 是描述。其余类型（dict 等）走 str() 会把 repr 当成一句看得见
        # 的观察拼进提示词，把协议异常静默变成内容。
        if content is not None and not isinstance(content, str):
            raise RuntimeError("vision_protocol_error")
        text = (content or "").strip()
        if not text:
            raise RuntimeError("vision_empty_reply")
        return text


def vision_profile_from_env() -> str:
    """生效的视觉档位（env > provider-env 文件 > disabled）。"""

    return (
        os.environ.get("SORA_VISION_PROFILE", "")
        or provider_env_file_settings().get("SORA_VISION_PROFILE", "")
        or "disabled"
    )


def vision_settings() -> dict[str, str] | None:
    """视觉网关的显式配置；未配置返回 None（零 Provider 默认）。"""

    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    key = pick("SORA_VISION_API_KEY")
    if not key:
        return None
    return {
        "api_key": key,
        "base_url": pick("SORA_VISION_BASE_URL") or "https://api.openai.com/v1",
        "model": pick("SORA_VISION_MODEL") or "gpt-4o-mini",
    }


def build_vision(profile_id: str | None = None) -> VisionClient:
    """按档位建端口；未配置或档位无效时返回 `DisabledVision`。"""

    profile = profile_id if profile_id is not None else vision_profile_from_env()
    if profile not in VISION_PROFILE_ENABLED:
        return DisabledVision()
    settings = vision_settings()
    if settings is None:
        return DisabledVision()
    return OpenAICompatibleVision(settings)
