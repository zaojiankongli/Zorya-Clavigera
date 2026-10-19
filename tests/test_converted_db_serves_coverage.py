"""U5: the converted database must serve a turn under BOTH key sources.

WHY THIS EXISTS
---------------
`privacy-vault-conversion-design-20261019.md` U5 recorded a real evidence gap: the
"converted db really serves a conversation" reading came only from the explicit
`SORA_DB_KEY` path. The **vault-derived key** path (convenience vault unlocks itself
via DPAPI in the preflight) had no such reading, and it is the path a user actually
has when they created a vault.

`core/scripts/verify_converted_db_serves.py` now runs two cases -- `env-key` and
`vault-key` -- and this static test keeps the second one from disappearing silently:

* the script must still name both cases;
* the vault-key case must run with NO `SORA_DB_KEY`, which is enforced by stripping
  the ambient variable rather than trusting the caller's environment (otherwise the
  second case silently repeats the first);
* the probe must stay a `perf_all` member, because a verifier nobody runs is the
  original defect.

The behavioural half is the script itself; this file only prevents the evidence from
being quietly reduced back to one case.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "core" / "scripts" / "verify_converted_db_serves.py"


def test_the_probe_runs_both_key_sources() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert 'run_case("env-key", use_vault=False)' in source, (
        "the explicit SORA_DB_KEY case is the original reading; keep it"
    )
    assert 'run_case("vault-key", use_vault=True)' in source, (
        "U5's gap is the vault-derived key case -- removing it puts the gap back"
    )
    assert "CONVERTED_DB_SERVES_OK" in source


def test_the_vault_key_case_cannot_get_a_key_from_the_environment() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    strip = 'env = {k: v for k, v in os.environ.items() if k != "SORA_DB_KEY"}'
    assert strip in source, (
        "the vault-key case must strip any ambient SORA_DB_KEY: without this the case "
        "would silently fall back to the env key and prove nothing"
    )
    assert 'serve_env = {} if use_vault else {"SORA_DB_KEY": KEY}' in source


def test_the_probe_is_a_perf_member() -> None:
    from sora.performance import DEFAULT_PERFORMANCE_REGISTRY

    ids = [spec.id for spec in DEFAULT_PERFORMANCE_REGISTRY.specs]
    assert "converted-db-serves" in ids, (
        "the U5 verifier must be a gate member, not an on-demand script nobody runs"
    )
