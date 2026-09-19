# Assemble the NSIS probe payload and build the installer.
# Layout produced under dist\sora-nsis-probe:
#   sora-shell.exe                       (Tauri release build)
#   core\dist\sora-core\{sora-core.exe, _internal\}   (PyInstaller onedir)
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File installer\assemble_probe.ps1
$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$frozen = Join-Path $repo "core\dist\sora-core"
$shellExe = Join-Path $repo "shell\src-tauri\target\release\sora-shell.exe"
$payload = Join-Path $repo "dist\sora-nsis-probe"

if (-not (Test-Path $frozen)) {
    Write-Host "freezed core missing; run: powershell -File core\scripts\build_core_exe.ps1"
    exit 1
}
if (-not (Test-Path $shellExe)) {
    Write-Host "sora-shell.exe missing; run: cd shell; pnpm tauri build"
    exit 1
}

if (Test-Path $payload) { Remove-Item -Recurse -Force $payload }
New-Item -ItemType Directory -Force -Path (Join-Path $payload "core\dist") | Out-Null
Copy-Item $shellExe $payload
Copy-Item -Recurse -Force $frozen (Join-Path $payload "core\dist\sora-core")

$nsis = Get-Command makensis -ErrorAction SilentlyContinue
if (-not $nsis) {
    $candidates = @(
        "C:\Program Files (x86)\NSIS\makensis.exe",
        "C:\Program Files\NSIS\makensis.exe",
        "$env:LOCALAPPDATA\Programs\NSIS\makensis.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { $nsis = $c; break }
    }
}
if (-not $nsis) {
    Write-Host "makensis not found; install NSIS (winget install -e --id NSIS.NSIS)"
    exit 1
}

& $nsis /DINSTALL_ROOT="$payload" /DPRODUCT_VERSION="0.1.1" (Join-Path $PSScriptRoot "sora.nsi")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "Installer: $repo\installer\Sora-Setup-probe.exe"
Get-Item (Join-Path $PSScriptRoot "Sora-Setup-probe.exe") | Select-Object FullName, Length
