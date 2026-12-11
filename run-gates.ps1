# Run the verification gates for the QQ channel slices (2026-11-23) and write
# everything to output\gates\ so the result can be read back without copy-paste.
#
# Usage (from the repo root):
#   powershell -ExecutionPolicy Bypass -File .\run-gates.ps1          # targeted gates (a few minutes)
#   powershell -ExecutionPolicy Bypass -File .\run-gates.ps1 -Full    # also the full pytest suite (~30 min)
#
# Output:
#   output\gates\gates-latest.log      full output of every step
#   output\gates\gates-summary.txt     one line per step: name, exit code, seconds
#
# This file is ASCII on purpose: Windows PowerShell 5 reads a BOM-less script as ANSI.

param([switch]$Full)

$ErrorActionPreference = 'Continue'
$repo = $PSScriptRoot
$core = Join-Path $repo 'core'
$outDir = Join-Path $repo 'output\gates'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$log = Join-Path $outDir 'gates-latest.log'
$summary = Join-Path $outDir 'gates-summary.txt'
Remove-Item -ErrorAction SilentlyContinue $log, $summary

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'

function Write-Log([string]$text) {
    $text | Out-File -FilePath $log -Append -Encoding utf8
    Write-Host $text
}

function Run-Step([string]$name, [string]$workdir, [string]$command) {
    Write-Log ''
    Write-Log ('=' * 78)
    Write-Log "STEP $name"
    Write-Log "  cwd: $workdir"
    Write-Log "  cmd: $command"
    Write-Log ('=' * 78)
    $started = Get-Date
    Push-Location $workdir
    try {
        cmd /c "$command 2>&1" | ForEach-Object {
            $_ | Out-File -FilePath $log -Append -Encoding utf8
            Write-Host $_
        }
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    $secs = [int]((Get-Date) - $started).TotalSeconds
    Write-Log "STEP $name -> exit $code ($secs s)"
    "{0,-28} exit {1,-4} {2,6}s" -f $name, $code, $secs | Out-File -FilePath $summary -Append -Encoding utf8
}

Write-Log "gates started $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  full=$Full"

# 1. Toolchain sanity (AGENTS.md: check the ruff that uv actually resolves).
Run-Step 'versions' $core 'uv --version && uv run python --version && uv run ruff --version'

# 2. Regenerate the provider-env artifacts that were hand-edited, then show any drift.
Run-Step 'generate_provider_env' $core 'uv run python scripts/generate_provider_env.py'
Run-Step 'generated_diff' $repo 'git diff --stat -- shell/src-tauri/src/provider_env_generated.rs shell/src/composables/providerEnvSchema.generated.ts && git diff -- shell/src-tauri/src/provider_env_generated.rs shell/src/composables/providerEnvSchema.generated.ts'

# 3. Targeted tests for the three slices plus the gates they touch.
$targeted = @(
    '../tests/test_onebot_channel.py',
    '../tests/test_memory_person_scope.py',
    '../tests/test_session_context.py',
    '../tests/test_memory_write.py',
    '../tests/test_memory_group_injection.py',
    '../tests/test_memory_scope_access.py',
    '../tests/test_memory_scope_access_independent.py',
    '../tests/test_memory_world.py',
    '../tests/test_share_learning.py',
    '../tests/test_gateway.py',
    '../tests/test_deferred_reply.py',
    '../tests/test_reply_hold.py',
    '../tests/test_reply_pacing.py',
    '../tests/test_audience_ingest.py',
    '../tests/test_group_chatter.py',
    '../tests/test_user_rhythm.py',
    '../tests/test_relationship_history.py',
    '../tests/test_energy_load.py',
    '../tests/test_time_initiatives.py',
    '../tests/test_gateway_error_text_covers_codes.py'
) -join ' '
Run-Step 'pytest_targeted' $core "uv run pytest -c pytest.ini -q --tb=short -rfE $targeted"

# 4. Structural gates named in AGENTS.md.
$structural = @(
    '../tests/test_architecture_layers.py',
    '../tests/test_ddl_single_source.py',
    '../tests/test_adr_tables.py',
    '../tests/test_core_context_contract.py',
    '../tests/test_ipc_dispatch.py',
    '../tests/test_provider_env_schema.py'
) -join ' '
Run-Step 'pytest_structural' $core "uv run pytest -c pytest.ini -q --tb=short -rfE $structural"

# 5. Lint and doc claims.
Run-Step 'ruff' $core 'uv run ruff check src ../tests scripts ../scripts'
Run-Step 'doc_claims' $core 'uv run python scripts/doc_claims.py'
Run-Step 'lint_scripts' $core 'uv run python scripts/lint_scripts.py'

# 6. Optional: the full suite.
if ($Full) {
    Run-Step 'pytest_full' $core 'uv run pytest -c pytest.ini -q --tb=short -rfE'
    Run-Step 'verify_onebot_channel' $core 'uv run python scripts/verify_onebot_channel.py'
}

Write-Log ''
Write-Log "gates finished $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
Write-Log 'SUMMARY:'
Get-Content $summary | ForEach-Object { Write-Log "  $_" }
Write-Host ''
Write-Host "Log:     $log"
Write-Host "Summary: $summary"
