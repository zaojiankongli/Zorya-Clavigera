# Launch Sora with the data root inside this repo (sandbox-safe).
#
# WHY THIS FILE EXISTS
#   This machine currently enforces a machine-level sandbox
#   (service CodexSandboxService.OpenAI.Codex, filter driver ClawFlt).
#   Measured 2026-10-19 from an INDEPENDENT scheduled process (not this agent):
#     this repo      write OK        TEMP        write OK
#     %LOCALAPPDATA% write DENIED    Desktop     write DENIED
#     Downloads      write DENIED    C:\         write DENIED
#   Any app whose data lives in %LOCALAPPDATA%\Sora therefore cannot start Core:
#   the migration step gets "attempt to write a readonly database" and Core exits 1.
#
# THE FIX (supported by the code, not a hack)
#   shell/src-tauri/src/lib.rs:320  data_root()
#       -> %LOCALAPPDATA%\Sora   (falls back to %TEMP%\Sora)
#   The shell READS the LOCALAPPDATA variable, so pointing it at a writable
#   directory moves the whole app (database, config, vault) with it.
#
#   This script points LOCALAPPDATA at <repo>\output\appdata, which contains a
#   COPY of your real %LOCALAPPDATA%\Sora. Your original data is not modified.

$ErrorActionPreference = 'Stop'

$repo = $PSScriptRoot
$core = Join-Path $repo 'core'
$py   = Join-Path $core '.venv\Scripts\python.exe'
$fake = Join-Path $repo 'output\appdata'
$dataRoot = Join-Path $fake 'Sora'

if (-not (Test-Path $py)) {
    Write-Host "Core venv not found: $py"
    Write-Host "Run first:  cd core ; uv sync --extra dev --extra vector"
    exit 1
}

if (-not (Test-Path (Join-Path $dataRoot 'data\state.db'))) {
    Write-Host "No staged data root at $dataRoot"
    Write-Host 'Copy it first:  Copy-Item "$env:LOCALAPPDATA\Sora" "$dataRoot" -Recurse'
    exit 1
}

$real = $env:LOCALAPPDATA
$env:SORA_CORE_CMD = "$py -m sora"
$env:LOCALAPPDATA  = $fake

Write-Host "SORA_CORE_CMD = $($env:SORA_CORE_CMD)"
Write-Host "LOCALAPPDATA  = $($env:LOCALAPPDATA)   (real one: $real)"
Write-Host "data root     = $dataRoot"
Write-Host ""

Set-Location (Join-Path $repo 'shell')
Write-Host "starting: pnpm tauri dev"
pnpm tauri dev
