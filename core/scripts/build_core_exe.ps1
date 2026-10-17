# Build PyInstaller onedir for sora-core (Windows)
# Usage: powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1
#
# The `-ExecutionPolicy Bypass` is not decoration: the default policy on a
# stock Windows box refuses unsigned scripts, so the bare `powershell -File`
# form fails with "is not digitally signed" before the build starts.
#
# This deletes dist/ before building, so an interrupted run leaves an exe with
# no `_internal/` tree -- a launcher with no interpreter. `frozen_smoke.py`
# reports that as FROZEN_SMOKE_INCOMPLETE rather than as a Core READY defect.
$ErrorActionPreference = "Stop"
$core = $PSScriptRoot
if ((Split-Path -Leaf $core) -eq "scripts") {
    $core = Split-Path -Parent $core
}

Set-Location $core
$dist = Join-Path $core "dist\sora-core"
$work = Join-Path $core "build\pyinstaller"

if (Test-Path $dist) { Remove-Item -Recurse -Force $dist }
if (Test-Path $work) { Remove-Item -Recurse -Force $work }

$py = Join-Path $core ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "Creating venv via uv..."
    uv sync --extra dev
    $py = Join-Path $core ".venv\Scripts\python.exe"
}

# uv venv has no pip; run pyinstaller via uv
Write-Host "Ensuring pyinstaller via uv..."
uv pip install --python $py "pyinstaller==6.22.3" | Out-Host
if ($LASTEXITCODE -ne 0) {
    uv run --with pyinstaller==6.22.3 python -c "import PyInstaller; print(PyInstaller.__version__)"
}

$pyArgs = [System.Collections.Generic.List[string]]::new()
$pyArgs.AddRange([string[]]@(
    "--noconfirm",
    "--clean",
    "--onedir",
    "--name", "sora-core",
    "--paths", (Join-Path $core "src"),
    "--hidden-import", "aiosqlite",
    "--hidden-import", "uvicorn.logging",
    "--hidden-import", "uvicorn.loops.auto",
    "--hidden-import", "uvicorn.protocols.http.auto",
    "--hidden-import", "uvicorn.protocols.websockets.auto",
    "--hidden-import", "uvicorn.lifespan.on",
    "--collect-submodules", "sora",
    "--distpath", (Join-Path $core "dist"),
    "--workpath", $work,
    "--specpath", $work
))

$vecOk = $false
try {
    $vecDll = & $py -c "import sqlite_vec,os; print(os.path.dirname(sqlite_vec.__file__))"
    if ($LASTEXITCODE -eq 0 -and $vecDll) {
        Write-Host "sqlite-vec at $vecDll"
        $pyArgs.Add("--collect-binaries")
        $pyArgs.Add("sqlite_vec")
        $pyArgs.Add("--copy-metadata")
        $pyArgs.Add("sqlite-vec")
        $vecOk = $true
    }
} catch {
    Write-Host "sqlite-vec not available"
}
if (-not $vecOk) {
    Write-Host "building without sqlite-vec collect"
}

$entry = Join-Path $core "sora_entry.py"
Write-Host "PyInstaller $entry"
& $py -m PyInstaller @pyArgs $entry
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Built: $dist"
Get-ChildItem $dist | Select-Object Name, Length
