"""规格 §2.2 / inner-life §11：后台完成的思考不必立即通知，可以留待合适时机自然提起。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INNER = REPO / "core" / "src" / "sora" / "inner" / "inner_life.py"


def test_the_inner_layer_has_no_channel_to_speak_on_its_own() -> None:
    """私密想法不该有任何「自己开口」的通道：它只有存储与读取。"""

    source = INNER.read_text(encoding="utf-8")
    for word in ("emit", "initiative", "speak", "notify", "push"):
        assert word not in source, (
            f"inner_life 出现了自行开口的通道 {word!r}；想法应当等人来读，不是推送"
        )


def test_a_creative_impulse_is_a_list_not_an_interruption() -> None:
    """creative_impulses 的签名与文档都写着「清单」：没有回调、没有发帧。"""

    source = INNER.read_text(encoding="utf-8")
    start = source.index("async def creative_impulses")
    body = source[start : source.index("async def", start + 10)]
    assert "不必立即通知用户" in body
    assert "emit" not in body and "notify" not in body
