# M0 development-machine verification (not clean-machine acceptance)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Write-Host "== core tests =="
Set-Location (Join-Path $root "core")
uv sync --extra dev --extra vector
uv run ruff check src ../tests
uv run pytest -q
uv run python scripts/acceptance_smoke.py
Write-Host "== shell =="
Set-Location (Join-Path $root "shell")
pnpm install --frozen-lockfile
pnpm build
Set-Location (Join-Path $root "shell\src-tauri")
cargo test --lib
Write-Host "VERIFY_M0_OK (dev machine; clean Windows / NSIS / Live2D model still open)"
