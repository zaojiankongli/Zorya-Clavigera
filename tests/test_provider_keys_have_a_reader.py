"""设置页上的每个 Provider 键都要有人读：否则它是一个填了也没用的控件。"""

from __future__ import annotations

from pathlib import Path

from sora.provider_env import PROVIDER_ENV_FIELDS

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "core" / "src" / "sora"
SCRIPTS = ROOT / "core" / "scripts"
SHELL = ROOT / "shell" / "src"


def _corpus() -> str:
    """读键的地方：生产代码、脚本、壳。声明文件自己不算。"""

    parts: list[str] = []
    for root in (CORE, SCRIPTS, SHELL):
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in {".py", ".ts", ".vue"}:
                continue
            if path.name == "provider_env.py":
                continue
            parts.append(path.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(parts)


def test_every_declared_key_has_a_reader_or_says_why_not() -> None:
    """没人读的键必须在自己的说明里写清为什么还留着。"""

    corpus = _corpus()
    silent: list[str] = []
    for field in PROVIDER_ENV_FIELDS:
        if field.key in corpus:
            continue
        note = (field.note or "").strip()
        if len(note) < 20:
            silent.append(field.key)
    assert not silent, (
        "these Provider keys are on the settings page but nothing reads them, and their"
        f" note does not say why they stay: {silent}"
    )


def test_the_scan_reaches_the_keys_that_are_read() -> None:
    """先确认扫描覆盖到了读键的地方，否则上面那条会空转。"""

    corpus = _corpus()
    assert "SORA_MODEL_PROFILE" in corpus
    assert "SORA_VOICE_PROFILE" in corpus
    assert len(PROVIDER_ENV_FIELDS) >= 40
