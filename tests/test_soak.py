from __future__ import annotations

from pathlib import Path

from sora.runtime.soak import SoakConfig, run_soak


async def test_soak_load_and_restart_drill(tmp_path: Path) -> None:
    """Miniature soak: message load + db growth + kill/restart persistence."""
    report = await run_soak(
        SoakConfig(
            messages=4,
            interval_s=0.05,
            restart_after=3,
            data_dir=tmp_path / "soak-data",
        )
    )
    assert report.sent == 4
    assert report.acked == 4
    assert report.failed == 0
    assert not report.errors
    assert report.db_bytes_end > report.db_bytes_start > 0
    assert report.restart_resumed is True
    assert report.snapshot_messages_after_restart >= 1
    assert report.duration_s < 120
