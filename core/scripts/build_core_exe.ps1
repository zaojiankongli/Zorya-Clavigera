# Build PyInstaller onedir for sora-core (Windows)
# Usage: powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1
#
# The `-ExecutionPolicy Bypass` is not decoration: the default policy on a
# stock Windows box refuses unsigned scripts, so the bare `powershell -File`
# form fails with "is not digitally signed" before the build starts.
#
# This builds into a staging directory and swaps only after the result is
# verified (see `Test-FrozenBuild` and the swap at the end). An interrupted or
# failed build therefore leaves the previous artifact in place, untouched.
# After the swap, shell/dist is copied to `admin-dist` beside the exe so the
# artifact serves /admin in the same shape as the portable package.
#
# That was not always true: until 2026-10-17 this script removed `dist/` first,
# so a failure anywhere cost the machine its working artifact -- and a COLLECT
# that died partway left an exe with no `_internal/` tree, i.e. a launcher with
# no interpreter, which runs and prints nothing. `frozen_smoke.py` reports that
# as FROZEN_SMOKE_INCOMPLETE rather than as a Core READY defect.
$ErrorActionPreference = "Stop"
$core = $PSScriptRoot
if ((Split-Path -Leaf $core) -eq "scripts") {
    $core = Split-Path -Parent $core
}

Set-Location $core
$dist = Join-Path $core "dist\sora-core"
$work = Join-Path $core "build\pyinstaller"

# Build into a staging dir and swap only after the build succeeds.
#
# Until 2026-10-17 this removed `$dist` first and then built. A failure anywhere
# in the build therefore left the machine with **no** working artifact -- and if
# PyInstaller died partway through COLLECT (the last step, which is what creates
# the output tree) it left an exe with no `_internal/` beside it, which is a
# launcher with no interpreter. Running that exe prints nothing at all, and the
# gate reported "could not parse READY line: ''" -- a diagnosis pointing at
# Core's READY protocol while the artifact was the problem.
#
# The old artifact is a real thing that works. Deleting it before knowing the
# replacement works is how a broken build costs a working one.
#
# Staging keeps `--name sora-core`, because PyInstaller names BOTH the output
# directory and the executable after it: building as `sora-core-staging` yields
# `sora-core-staging/sora-core-staging.exe`. The exe's name is load-bearing --
# `core_process.rs` looks for exactly `dist/sora-core/sora-core.exe` -- so a
# staging build must produce the same filename. Only the directory location
# differs, via `--distpath`.
$stagingRoot = Join-Path $core "dist-staging"
$staging = Join-Path $stagingRoot "sora-core"

# `_internal` is written AFTER the exe (verified: exe 13:24:08, _internal
# 13:24:10), so the exe alone is not evidence of a usable build -- the tree is
# complete only once `_internal/` exists next to it. Both names are checked
# because a build made with the wrong `--name` has the tree but not this exe.
function Test-FrozenBuild([string]$path) {
    return (Test-Path (Join-Path $path "sora-core.exe")) -and
           (Test-Path (Join-Path $path "_internal"))
}

if (Test-Path $stagingRoot) { Remove-Item -Recurse -Force $stagingRoot }
# --clean governs PyInstaller's own cache; the work dir is safe to drop because
# it is rebuilt from scratch on every run.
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
    "--distpath", $stagingRoot,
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
if ($LASTEXITCODE -ne 0) {
    Write-Host "build FAILED (exit $LASTEXITCODE); leaving the existing artifact untouched"
    if (Test-Path $dist) {
        Write-Host "the previous build at $dist is unchanged and still runnable"
    } else {
        Write-Host "there was no previous build at $dist"
    }
    # Remove the whole staging ROOT, not just `$staging`. Measured: a build that
    # failed in Analysis left an empty `dist-staging/` next to `dist/`, because
    # the removal below only targeted the `sora-core` child that never got
    # created. An empty staging root beside `dist/` reads as "a build directory
    # that failed to fill", which is the impression this script exists to avoid.
    if (Test-Path $stagingRoot) { Remove-Item -Recurse -Force $stagingRoot }
    exit $LASTEXITCODE
}

# Success means the staging tree is complete. Only now is the old one replaced.
if (-not (Test-FrozenBuild $staging)) {
    Write-Host "PyInstaller reported success but $staging is not a usable build"
    Write-Host "(missing sora-core.exe or _internal/); not touching $dist"
    if (Test-Path $stagingRoot) { Remove-Item -Recurse -Force $stagingRoot }
    exit 1
}

if (Test-Path $dist) { Remove-Item -Recurse -Force $dist }
Move-Item -LiteralPath $staging -Destination $dist
if (-not (Test-FrozenBuild $dist)) {
    Write-Host "the swap did not produce a usable build at $dist"
    exit 1
}
# Move-Item leaves the now-empty staging root behind; an empty `dist-staging/`
# next to `dist/` looks like a build directory that failed to fill.
if (Test-Path $stagingRoot) { Remove-Item -Recurse -Force $stagingRoot }

# The admin page travels with the Core artifact: frozen Core serves /admin from
# `admin-dist` next to the exe (gateway/admin.py's frozen candidate). The portable
# package (scripts/package_portable.py) copies shell/dist there; the bare exe build
# must produce the same shape, or every admin journey against this artifact
# measures a 404 while the source tree serves the page fine.
$shellDist = Join-Path (Split-Path -Parent $core) "shell\dist"
$adminDist = Join-Path $dist "admin-dist"
if (Test-Path (Join-Path $shellDist "admin.html")) {
    if (Test-Path $adminDist) { Remove-Item -Recurse -Force $adminDist }
    Copy-Item -Recurse -LiteralPath $shellDist -Destination $adminDist
    Write-Host "Admin page copied: $adminDist"
} else {
    Write-Host "WARNING shell/dist/admin.html is absent; /admin will answer 404 until the shell is built (pnpm build in shell/) and this script re-run"
}

Write-Host "Built: $dist"
Get-ChildItem $dist | Select-Object Name, Length
