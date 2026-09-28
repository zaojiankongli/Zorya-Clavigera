"""Frozen-exe migration CLI: --migrate-prepare / --migrate-accept."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from sora.__main__ import main


def _db_lineage(db: Path) -> dict:
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute(
            "SELECT key, value FROM app_meta WHERE key LIKE 'lineage.%'"
        ).fetchall()
    finally:
        conn.close()
    return {str(k).removeprefix("lineage."): str(v) for k, v in rows}


def test_prepare_then_accept_cli(tmp_path: Path, capsys) -> None:
    device_a = tmp_path / "设备A" / "data"
    device_b = tmp_path / "device B" / "data"  # 空格路径也顺带覆盖

    # device A: init + prepare (note is required positionally by the flag)
    rc = main(["--migrate-prepare", "搬到新电脑", "--data-dir", str(device_a)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out.split("MIGRATE_OK")[0])
    assert out["prepared"] is True
    package_dir = Path(out["package_dir"])
    token = out["handoff_token"]
    assert token.startswith("sora_")
    a_meta = _db_lineage(device_a / "state.db")
    assert a_meta["instance_state"] == "quiescing"

    # device B: accept into a fresh dir with spaces in the path
    rc = main(
        [
            "--migrate-accept",
            str(package_dir),
            "--migrate-token",
            token,
            "--data-dir",
            str(device_b),
        ]
    )
    assert rc == 0
    out2 = json.loads(capsys.readouterr().out.split("MIGRATE_OK")[0])
    assert out2["accepted"] is True
    assert out2["lineage"]["lineage_id"] == a_meta["lineage_id"]
    assert out2["new_writer_epoch"] == int(a_meta["writer_epoch"]) + 1

    b_meta = _db_lineage(device_b / "state.db")
    assert b_meta["lineage_id"] == a_meta["lineage_id"]
    assert b_meta["instance_state"] == "active"
    assert int(b_meta["writer_epoch"]) == int(a_meta["writer_epoch"]) + 1
    history = json.loads(b_meta["history"])
    assert any(h["kind"] == "handoff_receipt" for h in history)


def test_accept_cli_refuses_wrong_token(tmp_path: Path, capsys) -> None:
    device_a = tmp_path / "a"
    device_b = tmp_path / "b"
    rc = main(["--migrate-prepare", "迁移", "--data-dir", str(device_a)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out.split("MIGRATE_OK")[0])
    package_dir = Path(out["package_dir"])

    rc = main(
        [
            "--migrate-accept",
            str(package_dir),
            "--migrate-token",
            "wrong-token",
            "--data-dir",
            str(device_b),
        ]
    )
    assert rc == 1
    out2 = json.loads(capsys.readouterr().out.split("MIGRATE_FAIL")[0])
    assert out2["accepted"] is False
    assert not (device_b / "state.db").exists()


def test_prepare_and_accept_are_mutually_exclusive(tmp_path: Path, capsys) -> None:
    rc = main(
        [
            "--migrate-prepare",
            "x",
            "--migrate-accept",
            str(tmp_path),
            "--data-dir",
            str(tmp_path / "c"),
        ]
    )
    assert rc == 1
    assert "mutually exclusive" in capsys.readouterr().err
