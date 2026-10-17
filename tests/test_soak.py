from __future__ import annotations

from pathlib import Path

from sora.runtime.soak import SoakConfig, run_soak


def test_soak_drill_pins_the_instant_pacing_mode() -> None:
    """The drill reads the same at any hour.

    With the product default (``SORA_PACING`` unset -> human) every message sent
    outside her workday window is parked instead of answered, so a night run
    would wait forever on a turn that never starts -- the drill would report
    load it never measured. Pinning ``off`` in ``SoakConfig`` keeps this gate
    independent of the wall clock; the parking path keeps its own coverage in
    tests/test_reply_hold.py, tests/test_deferred_reply.py and the gateway
    regression in tests/test_gateway.py.
    """
    assert SoakConfig().pacing == "off"
    assert SoakConfig(pacing="human").pacing == "human"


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
