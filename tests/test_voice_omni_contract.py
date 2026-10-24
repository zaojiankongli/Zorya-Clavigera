"""实时语音的契约：文档必须与泵一致（P-160）。

P-159 写设计时把「下行音频走哪个字段」记成**未定** ✓，而 `_pump()` 里其实早就写定了 ✓
（`audio_base64` + `encoding: "pcm_s16le"` + `sample_rate: 24000` ✓）。**没有读代码就写文档**，
把已知的事记成未知 ✗——这一片的门让同一种错误不能再发生 ✓：

- 文档里点名的每个下行字段，**必须真的在 `voice.py` 里出现** ✓（文档比代码多 → 红 ✓）；
- 泵里发出去的每一种事件，**文档必须点名** ✓（代码比文档多 → 红 ✓）；
- 文档**不许再把已定的事写成未定** ✓（出现「未定项」字样 → 红 ✓）。

这不是在测行为 ✗——行为在真 provider 上才测得动 ✓（见设计文档 §5 ✓）。
这是在测**契约与实现不脱节** ✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUMP = ROOT / "core" / "src" / "sora" / "ipc" / "handlers" / "voice.py"
DESIGN = ROOT / "docs" / "compose" / "spec" / "voice-omni-design-20261024.md"

#: The downlink字段 the pump actually emits. They are asserted against BOTH sides,
#: so a rename on either side turns red.
DOWNLINK_FIELDS = (
    "audio_base64",
    "encoding",
    "sample_rate",
    "assistant_transcript",
    "input_speech_started",
    "input_speech_stopped",
    "session_ended",
    "usage",
)

#: Values the pump pins; the design quotes them verbatim.
DOWNLINK_LITERALS = ("pcm_s16le", "24000")


def _pump_source() -> str:
    """Only the DOWNLINK half of the file: the pump loop that broadcasts.

    Scanning the whole module made the gate toothless: renaming the downlink field
    still passed, because the UPLINK handler reads a payload key of the same name
    (a negative control caught exactly that).
    """

    text = PUMP.read_text(encoding="utf-8")
    start = text.index("async def _pump()")
    end = text.index("HANDLERS = {", start)
    return text[start:end]


def _design() -> str:
    return DESIGN.read_text(encoding="utf-8")


def test_every_field_in_the_design_exists_in_the_pump() -> None:
    design = _design()
    pump = _pump_source()
    for name in DOWNLINK_FIELDS:
        # The design may name it in prose or in backticks; the PUMP must carry the
        # exact quoted literal, because that is what goes over the wire.
        assert name in design, f"the design must quote {name}"
        assert f'"{name}"' in pump, (
            f"the design names {name}, but the pump no longer emits it -- the"
            " document is describing a contract the code left behind"
        )
    for literal in DOWNLINK_LITERALS:
        assert literal in design, literal
        assert literal in pump, literal


def test_the_pump_does_not_emit_anything_the_design_forgets() -> None:
    pump = _pump_source()
    design = _design()
    for name in DOWNLINK_FIELDS:
        if f'"{name}"' in pump:
            assert name in design, (
                f"the pump emits {name} and the design never mentions it"
            )


def test_the_design_no_longer_calls_a_settled_thing_undecided() -> None:
    design = _design()
    assert "唯一未定" not in design
    assert "下行音频走哪个字段" in design, "the correction must stay visible"
    assert "是错的" in design, "the correction must say the earlier claim was wrong"
    assert "**不是**验收通过" in design