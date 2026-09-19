# Signing pipeline preparation (M5: 签名安装单独准备).
# Uses a self-signed code-signing certificate — the full Authenticode flow
# rehearsal; production swaps in a real CA cert with the same commands.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File installer\sign_probe.ps1 [-Target installer\Sora-Setup-probe.exe]
param(
    [string]$Target = "$PSScriptRoot\Sora-Setup-probe.exe",
    [string]$Subject = "CN=Sora Dev Signing"
)
$ErrorActionPreference = "Stop"

$cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
    Where-Object { $_.Subject -eq $Subject -and $_.NotAfter -gt (Get-Date) } |
    Sort-Object NotAfter -Descending | Select-Object -First 1
if (-not $cert) {
    Write-Host "creating self-signed code-signing certificate ($Subject)..."
    $cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject $Subject `
        -CertStoreLocation Cert:\CurrentUser\My `
        -NotAfter (Get-Date).AddYears(2) -KeyUsage DigitalSignature
}
Write-Host "signing with: $($cert.Subject) thumbprint=$($cert.Thumbprint)"

$result = Set-AuthenticodeSignature -FilePath $Target -Certificate $cert
if ($result.Status -ne "Valid") {
    Write-Host "SIGN FAILED: $($result.Status) $($result.StatusMessage)"
    exit 1
}
Write-Host "SIGN_OK $($result.Status)"

# tamper rejection: flipping a byte inside the hash-covered range (mid-file;
# the PE tail is padding/appended data that Authenticode deliberately excludes)
$bytes = [System.IO.File]::ReadAllBytes($Target)
$offset = [int]($bytes.Length / 2)
$bytes[$offset] = $bytes[$offset] -bxor 0xFF
$tampered = "$Target.tampered"
[System.IO.File]::WriteAllBytes($tampered, $bytes)
$tamperCheck = Get-AuthenticodeSignature -FilePath $tampered
Remove-Item $tampered -Force
Write-Host "TAMPER CHECK (byte @$offset): $($tamperCheck.Status) (expect HashMismatch)"
if ($tamperCheck.Status -eq "Valid") {
    Write-Host "TAMPER NOT DETECTED — signing pipeline broken"
    exit 1
}
Write-Host "SIGN_PIPELINE_OK (valid signature + tamper rejection)"
