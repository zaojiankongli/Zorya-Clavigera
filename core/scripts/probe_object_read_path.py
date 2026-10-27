"""P-303 probe: can an encrypted object be read back, and does it refuse to lie?

P-302 measured that a sensitive object lands as AES-GCM ciphertext on disk
(`plaintext_on_disk: false`). It did NOT measure the read path, so three questions
were left open:

  1. does `open_bytes` actually decrypt back to the original bytes?
  2. with the vault SEALED, is the read refused (not silently returning ciphertext)?
  3. if one byte of the ciphertext is flipped, does it fail closed? -- AES-GCM is
     authenticated, so this must raise, never return corrupted plaintext.

Question 3 is the one that separates "encrypted" from "encrypted and trustworthy".
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import shutil
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
ROOT = REPO / "dist" / "_p303"
PASSWORD = "correct horse battery staple"
PLAINTEXT = "我的秘密是豆豆三岁了".encode()


async def main() -> int:
    shutil.rmtree(ROOT, ignore_errors=True)
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(REPO / "src"))
    from sora.config import resolve_paths
    from sora.continuity.vault import Vault
    from sora.store import apply_migrations, create_engine, dispose_engine
    from sora.store.objects import LocalObjectStore, object_path_for

    paths = resolve_paths(data_dir=data_dir, cache_dir=ROOT / "cache")
    paths.ensure()
    vault = Vault(paths.vault_path)
    vault.create_privacy(PASSWORD)

    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    store = LocalObjectStore(paths=paths, engine=engine, vault=vault)
    findings: dict = {}

    ref = await store.put_bytes(PLAINTEXT, media_type="text/plain")
    path = object_path_for(paths.objects, ref.object_key)

    # 1. read back
    try:
        back = store.open_bytes(ref.object_key)
        findings["read_back"] = {
            "matches": back == PLAINTEXT,
            "bytes": len(back),
        }
    except Exception as exc:  # noqa: BLE001
        findings["read_back"] = {"error": f"{type(exc).__name__}: {exc}"}
    print(f"1) read_back: {json.dumps(findings['read_back'], ensure_ascii=False)}")

    # 2. sealed vault must refuse, not return ciphertext
    vault.lock()
    try:
        leaked = store.open_bytes(ref.object_key)
        findings["sealed_refuses"] = {
            "refused": False,
            "returned_plaintext_is_original": leaked == PLAINTEXT,
            "returned_bytes": len(leaked),
        }
    except Exception as exc:  # noqa: BLE001
        findings["sealed_refuses"] = {
            "refused": True,
            "error_class": type(exc).__name__,
            "error": str(exc)[:120],
        }
    print(f"2) sealed_refuses: {json.dumps(findings['sealed_refuses'], ensure_ascii=False)}")

    # 3. one flipped ciphertext byte must fail closed
    vault.unlock(PASSWORD)
    original = path.read_bytes()
    tampered = bytearray(original)
    tampered[-1] ^= 0x01  # flip one bit of the last byte
    path.write_bytes(bytes(tampered))
    try:
        broken = store.open_bytes(ref.object_key)
        findings["tamper_detected"] = {
            "detected": False,
            "returned_bytes": len(broken),
            "returned_equals_original": broken == PLAINTEXT,
        }
    except Exception as exc:  # noqa: BLE001
        findings["tamper_detected"] = {
            "detected": True,
            "error_class": type(exc).__name__,
            "error": str(exc)[:120],
        }
    print(f"3) tamper_detected: {json.dumps(findings['tamper_detected'], ensure_ascii=False)}")
    path.write_bytes(original)

    await dispose_engine(engine)
    print(f"PROBE_RESULT {json.dumps(findings, ensure_ascii=False)}")

    ok = (
        findings["read_back"].get("matches") is True
        and findings["sealed_refuses"].get("refused") is True
        and findings["tamper_detected"].get("detected") is True
    )
    print("PROBE_OBJECT_READ_OK" if ok else "PROBE_OBJECT_READ_FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))