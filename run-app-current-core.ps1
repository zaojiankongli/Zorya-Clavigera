# Start the Sora shell with the Core from CURRENT SOURCE (bypasses the stale frozen package).
#
# Why this file exists:
#   The shell resolves Core in this order (shell/src-tauri/src/core_process.rs):
#     1. SORA_CORE_CMD
#     2. core\dist\sora-core\sora-core.exe      <- frozen package, built 2026-10-18 22:04
#     3. uv run --project core python -m sora   <- dev fallback
#   The frozen package predates the vault-conversion work committed on 2026-10-19
#   (commits c5e0664 / 1969bf9). Running "pnpm tauri dev" as-is starts the OLD Core,
#   so you would be testing yesterday's behaviour.
#
#   This script points SORA_CORE_CMD at the core venv interpreter instead.
#
# IMPORTANT: SORA_CORE_CMD is split on whitespace (core_process.rs:664), so the
# path must NOT be quoted -- quoting makes the quotes part of the path and the
# interpreter is not found (measured: "Project directory "\...\core" does not exist").

$ErrorActionPreference = 'Stop'

$repo = $PSScriptRoot
$core = Join-Path $repo 'core'
$py   = Join-Path $core '.venv\Scripts\python.exe'

if (-not (Test-Path $py)) {
    Write-Host "Core venv not found: $py"
    Write-Host "Run first:  cd core ; uv sync --extra dev --extra vector"
    exit 1
}

$env:SORA_CORE_CMD = "$py -m sora"
Write-Host "SORA_CORE_CMD = $($env:SORA_CORE_CMD)"

$frozen = Join-Path $core 'dist\sora-core\sora-core.exe'
if (Test-Path $frozen) {
    $age = (Get-Item $frozen).LastWriteTime
    Write-Host "NOTE: bypassing frozen package ($frozen, built $age)"
}

Set-Location (Join-Path $repo 'shell')
Write-Host "starting: pnpm tauri dev"
pnpm tauri dev
