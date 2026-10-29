"""Walk the QQ channel end to end against a local stand-in for QQ (2026-10-20).

Run: uv run python scripts/verify_qq_channel.py

WHAT THIS PROVES
----------------
The QQ official-bot channel is OUTBOUND: QQ pushes events onto OUR websocket and we
answer with REST. Every existing test drives the ADAPTER in-process (tests/
test_qq_adapter.py), so the wiring between that adapter and a real Core process --
gateway dispatch -> claim -> conversation turn -> reply -> REST -- was never
exercised end to end. The adapter module says so itself: "真实 QQ 号收发仍未验收：
全部用例只打本地假服务".

This drill does exactly that part, with a local stand-in for QQ
(tests/qq_fake_server.py) so it needs no real credentials and never touches QQ:

  1. a real Core boots with SORA_QQ_* pointing at the stand-in;
  2. the adapter connects and identifies (the token round trip is real HTTP);
  3. a C2C message from an allowlisted openid is pushed to it;
  4. Core answers, and the answer goes back over REST to the right target.

WHAT IT DOES NOT PROVE
---------------------
That a real QQ account works. That needs real credentials (a registered QQ bot), a
real network and a real sender; the steps are written down in
docs/compose/spec/qq-channel-20261020.md.

Exit 0 on success with the marker QQ_CHANNEL_E2E_OK; the drill prints what it
measured either way.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import shutil
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = REPO / "dist" / "_qq_channel_drill"
OPENID = "openid-drill-sender-0001"
APP_ID = "drill-app-id"
APP_SECRET = "drill-app-secret"
CONNECT_TIMEOUT_S = 45.0
REPLY_TIMEOUT_S = 90.0


def _env(api_base: str, token_base: str) -> dict[str, str]:
    """A Core environment with NO inherited provider configuration.

    The point of the drill is that the channel itself works; an inherited real key
    would make the answer depend on someone else's account.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("SORA_")}
    env.update(
        {
            "SORA_MODEL_PROFILE": "offline-v1",
            "SORA_VOICE_PROFILE": "disabled",
            "SORA_PACING": "off",
            "SORA_QQ_APP_ID": APP_ID,
            "SORA_QQ_APP_SECRET": APP_SECRET,
            "SORA_QQ_API_BASE": api_base,
            "SORA_QQ_TOKEN_BASE_URL": token_base,
            "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }
    )
    return env


async def main() -> int:
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    # P-379: `or_force` also covers the case the probing pin cannot -- it returns None
    # when every candidate base refuses the probe write, and that used to be read here
    # as "proceed".
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    sys.path.insert(0, str(REPO / "tests"))
    sys.path.insert(0, str(REPO / "core" / "src"))
    from qq_fake_server import QqFakeServer, c2c_event

    shutil.rmtree(ROOT, ignore_errors=True)
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True)
    (ROOT / "cache").mkdir(parents=True)

    async with QqFakeServer() as fake:
        env = _env(fake.rest_base, fake.token_base)
        env["SORA_DATA_ROOT"] = str(ROOT)
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "sora",
                "--data-dir",
                str(data_dir),
                "--cache-dir",
                str(ROOT / "cache"),
                "--host",
                "127.0.0.1",
                "--port",
                "0",
            ],
            cwd=str(REPO / "core"),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        tail: list[str] = []
        try:
            await fake.wait_for_connection(CONNECT_TIMEOUT_S)
            identify = await fake.wait_for_identify(15.0)
            print(
                "[drill] connected; identify intents="
                + str((identify.get("d") or {}).get("intents"))
            )
            await fake.push(
                c2c_event(message_id="drill-msg-1", openid=OPENID, content="在吗？")
            )
            sends = await fake.wait_for_sends(1, timeout=REPLY_TIMEOUT_S)
            first = sends[0]
            print(
                f"[drill] replied kind={first['kind']} target={first['target']} "
                f"chars={len(first['content'] or '')} msg_type={first['msg_type']}"
            )
            problems: list[str] = []
            if first["kind"] != "c2c":
                problems.append(f"the reply went to the wrong kind: {first['kind']}")
            if first["target"] != OPENID:
                problems.append(
                    f"the reply went to the wrong target: {first['target']}"
                )
            if not (first["content"] or "").strip():
                problems.append("the reply had no content")
            if first["msg_type"] != 0:
                problems.append(f"msg_type must be 0 (text), got {first['msg_type']}")
            if fake.misrouted_token_requests:
                problems.append("the token call landed on the business host")
            if fake.misrouted_business_requests:
                problems.append(
                    "business traffic landed on the token host: "
                    + str(fake.misrouted_business_requests)
                )
            if problems:
                for problem in problems:
                    print(f"[drill] PROBLEM {problem}")
                return 1
        except Exception as exc:  # noqa: BLE001 - a drill reports, it does not raise
            print(f"[drill] FAILED: {type(exc).__name__}: {exc}")
            return 1
        finally:
            proc.kill()
            try:
                out, _ = proc.communicate(timeout=20)
                tail = (out or "").splitlines()[-25:]
            except subprocess.TimeoutExpired:
                pass
            for line in tail:
                print("   " + line[:200])
    print("QQ_CHANNEL_E2E_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
