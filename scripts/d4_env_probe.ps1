$os = Get-CimInstance Win32_OperatingSystem
"OS=" + $os.Caption + " " + $os.Version + " build " + $os.BuildNumber
$wv = (Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}' -ErrorAction SilentlyContinue).pv
if (-not $wv) { $wv = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}' -ErrorAction SilentlyContinue).pv }
"WebView2=" + $wv
Get-CimInstance Win32_VideoController | ForEach-Object {
  "GPU: " + $_.Name + " | " + $_.CurrentHorizontalResolution + "x" + $_.CurrentVerticalResolution +
    " | driver " + $_.DriverVersion + " | status " + $_.Status
}
Get-CimInstance -Namespace root\cimv2 Win32_DesktopMonitor | ForEach-Object {
  "MON: " + $_.Name + " | " + $_.ScreenWidth + "x" + $_.ScreenHeight
}
"ScalePercent=" + (Get-ItemProperty 'HKCU:\Control Panel\Desktop\WindowMetrics' -ErrorAction SilentlyContinue).AppliedDPI
$tauri = Get-Content -Raw -Encoding UTF8 (Join-Path (Get-Location) "shell\src-tauri\tauri.conf.json")
if ($tauri -match '"version"\s*:\s*"([^"]+)"') { "tauri.conf.json version=" + $Matches[1] }
"shell/src-tauri/tauri.conf.json exists=" + (Test-Path "shell\src-tauri\tauri.conf.json")
"freeze exe=" + (Test-Path "core\dist\sora-core\sora-core.exe")
if (Test-Path "core\dist\sora-core\sora-core.exe") {
  $e = Get-Item "core\dist\sora-core\sora-core.exe"
  "  mtime=" + $e.LastWriteTime.ToString("s") + " size=" + $e.Length
}
