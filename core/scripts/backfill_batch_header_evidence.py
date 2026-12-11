# 一次性回填：11-21 之前证据里的批次头挡住了事实抽取。
#
# Run: uv run python scripts/backfill_batch_header_evidence.py [--apply]
#
# 默认 dry-run：只读数据目录，打印将新增的事实，一行也不写。
# --apply：先备份 state.db 与 memory-independent.db，再走运行时的抽取/提交路径，
#          断言挂回原 evidence id，幂等（已抽过的三元组不会再建）。
# 要求 Core 未运行；检测到 sora-core.exe / Sora.exe 就拒绝执行。
# 只对主人私聊来源的证据动手：Gateway 来源、来源判断不了的都跳过。

from __future__ import annotations

import argparse
import asyncio
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "src"))

BATCH_HEADER = "（下面几条是刚才发来的消息"
TIMESTAMP_PREFIX = re.compile(r"^\[\d{2}-\d{2}\s+\d{1,2}:\d{2}\]\s*")
GATEWAY_CONVERSATION = "Gateway:"
CORE_PROCESSES = ("sora-core.exe", "Sora.exe")


def real_data_dir() -> Path:
    return Path.home() / "AppData" / "Local" / "Sora" / "data"


def core_is_running() -> str:
    if sys.platform != "win32":
        return ""
    try:
        output = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"cannot check running processes: {exc}") from exc
    for line in output.splitlines():
        name = line.split(",", 1)[0].strip().strip('"').lower()
        if name in {item.lower() for item in CORE_PROCESSES}:
            return name
    return ""


def strip_batch_header(content: str, *, speaker_name: str = "") -> str:
    """只剥首行说明与时间戳；昵称前缀只在确认是已知说话人时剥。

    主人桌面私聊的批次行是 `[MM-DD HH:MM] 内容`，没有昵称前缀。不能无条件按
    `：`切：`朋友说：我喜欢猫` 会被改写成 `我喜欢猫`，绕开抽取层的转述守卫；
    `我的爱好：跑步` 会被切掉主语。拿不到已知说话人显示名时一律不剥前缀。
    """
    lines: list[str] = []
    for raw in content.split("\n"):
        line = raw.strip()
        if not line or line.startswith("（"):
            continue
        line = TIMESTAMP_PREFIX.sub("", line)
        if speaker_name and "：" in line:
            prefix, rest = line.split("：", 1)
            if prefix.strip() == speaker_name:
                line = rest.strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def known_speaker_name(data_dir: Path) -> str:
    """会话已知的说话人显示名；拿不到就返回空，交给抽取守卫判断。"""
    db = data_dir / "state.db"
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT nickname FROM onboarding_state WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    return str(row[0]).strip() if row and row[0] else ""


def owner_evidence(data_dir: Path) -> list[dict[str, str]]:
    """只读地列出可回填的证据；来源判断不了的也列出来，交给调用方跳过。"""

    db = data_dir / "state.db"
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT e.id, e.content, e.occurred_at, e.recorded_at,
                   c.title, COALESCE(m.produced_by, '')
            FROM evidence_events e
            JOIN conversations c ON c.id = e.conversation_id
            LEFT JOIN messages m ON m.id = e.message_id
            WHERE e.kind = 'user_turn' AND e.content LIKE ?
            ORDER BY e.recorded_at, e.rowid
            """,
            (f"%{BATCH_HEADER}%",),
        ).fetchall()
    finally:
        conn.close()
    out: list[dict[str, str]] = []
    for eid, content, occurred, recorded, title, produced_by in rows:
        if title.startswith(GATEWAY_CONVERSATION) or produced_by == "text-surface":
            reason = "gateway-source"
        elif title == "对话" and not produced_by:
            reason = ""
        else:
            reason = "unknown-source"
        out.append(
            {
                "id": str(eid),
                "content": str(content or ""),
                "occurred_at": str(occurred or ""),
                "recorded_at": str(recorded or ""),
                "skip_reason": reason,
            }
        )
    return out


def existing_keys(data_dir: Path) -> set[tuple[str, str, str]]:
    db = data_dir / "state.db"
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT subject, predicate, object FROM assertions WHERE status = 'active'"
        ).fetchall()
    finally:
        conn.close()
    return {(str(s), str(p), str(o)) for s, p, o in rows}


def backup_databases(data_dir: Path) -> list[Path]:
    """SQLite online backup first; file-copy fallback includes -wal/-shm.

    `shutil.copy2` of the main file alone can miss committed pages when the database
    is in WAL mode. `Connection.backup()` takes a consistent snapshot from a live
    connection. If a database is encrypted or otherwise cannot be opened, copy the
    sidecars too so the files can still be restored together.
    """
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backups: list[Path] = []
    for name in ("state.db", "memory-independent.db"):
        source = data_dir / name
        if not source.is_file():
            raise RuntimeError(f"missing database: {source}")
        target = data_dir / f"{source.stem}.backfill-{stamp}{source.suffix}"
        try:
            source_conn = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
            target_conn = sqlite3.connect(target)
            try:
                source_conn.backup(target_conn)
            finally:
                target_conn.close()
                source_conn.close()
        except sqlite3.Error:
            if target.exists():
                target.unlink()
            for path in (source, Path(str(source) + "-wal"), Path(str(source) + "-shm")):
                if not path.is_file():
                    continue
                suffix = path.name[len(source.name):]
                fallback = data_dir / f"{source.stem}.backfill-{stamp}{source.suffix}{suffix}"
                shutil.copy2(path, fallback)
                backups.append(fallback)
            continue
        backups.append(target)
    return backups


async def apply_backfill(
    data_dir: Path,
    plans: list[dict[str, object]],
) -> None:
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.store import CognitionStore
    from sora.memory.contract import MemoryCandidate
    from sora.memory.providers.independent.provider import IndependentMemoryProvider
    from sora.store import create_engine, dispose_engine

    engine = await create_engine(data_dir / "state.db")
    cognition = CognitionStore(engine)
    committer = CognitiveCommitter(engine)
    provider = IndependentMemoryProvider(data_dir / "memory-independent.db")
    await provider.open()
    predicate_text = {
        "likes": "喜欢",
        "dislikes": "不喜欢",
        "is": "是",
        "has": "有",
        "name": "叫",
    }
    try:
        for plan in plans:
            eid = str(plan["evidence_id"])
            for fact in plan["facts"]:  # type: ignore[index]
                key = (
                    str(fact["subject"]),
                    str(fact["predicate"]),
                    str(fact["object"]),
                )
                confidence = float(fact.get("confidence", 1.0))

                async def apply_assertion(
                    conn, *, _key=key, _eid=eid, _confidence=confidence
                ) -> dict[str, object]:
                    assertion = await cognition.upsert_assertion(
                        subject=_key[0],
                        predicate=_key[1],
                        object=_key[2],
                        source_evidence_id=_eid,
                        confidence=_confidence,
                        _conn=conn,
                    )
                    if assertion is None:
                        return {"accepted": False}
                    return {
                        "accepted": True,
                        "assertion_id": assertion.id,
                        "subject": assertion.subject,
                        "predicate": assertion.predicate,
                        "object": assertion.object,
                    }

                result = await committer.commit(
                    owner="memory",
                    evidence=[f"evidence:{eid}"],
                    change={
                        "kind": "backfill-batch-header-evidence",
                        "subject": key[0],
                        "predicate": key[1],
                        "object": key[2],
                    },
                    apply=apply_assertion,
                )
                if not result:
                    continue
                predicate = predicate_text.get(key[1], key[1])
                await provider.remember(
                    MemoryCandidate(
                        type="fact",
                        scope="private",
                        privacy="private",
                        claim={
                            "subject": key[0],
                            "predicate": key[1],
                            "object": key[2],
                            "value": key[2],
                        },
                        narrative=f"{key[0]}{predicate}{key[2]}",
                        source=eid,
                        confidence=0.8,
                        extra={"backfill": True},
                    )
                )
    finally:
        await provider.close()
        await dispose_engine(engine)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="override the data directory (for testing on a copy only)",
    )
    args = parser.parse_args()

    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()

    running = core_is_running()
    if running:
        print(f"Core is running ({running}); stop it before backfilling.")
        return 1

    data_dir = args.data_dir or real_data_dir()
    evidence = owner_evidence(data_dir)
    already = existing_keys(data_dir)
    speaker_name = known_speaker_name(data_dir)
    from sora.cognition.encoding import extract_user_assertions

    plans: list[dict[str, object]] = []
    skipped: dict[str, int] = {}
    processed = 0
    total_facts = 0
    for row in evidence:
        reason = row["skip_reason"]
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        processed += 1
        facts = [
            fact
            for fact in extract_user_assertions(
                strip_batch_header(row["content"], speaker_name=speaker_name)
            )
            if (str(fact["subject"]), str(fact["predicate"]), str(fact["object"]))
            not in already
        ]
        if not facts:
            continue
        plans.append({"evidence_id": row["id"], "facts": facts, "source": row["content"]})
        total_facts += len(facts)

    print(f"evidence rows: {len(evidence)}; processed owner rows: {processed}")
    print(f"skipped: {skipped}")
    print(f"new facts: {total_facts}")
    for plan in plans:
        for fact in plan["facts"]:  # type: ignore[index]
            print(
                "WOULD ADD",
                f"{fact['subject']}/{fact['predicate']}/{fact['object']}",
                "| source:",
                str(plan["source"]).split("\n")[1][:80],
            )

    if not args.apply:
        print("DRY_RUN_OK (nothing written)")
        return 0

    if not plans:
        print("APPLY_OK (nothing to write)")
        return 0

    backups = backup_databases(data_dir)
    print("backups:", [str(path) for path in backups])
    asyncio.run(apply_backfill(data_dir, plans))
    print("APPLY_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
