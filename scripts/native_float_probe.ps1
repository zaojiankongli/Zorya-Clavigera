# P-06 native float probe: measure the REAL window flags of the packaged app.
#
# Usage (from the repo root):
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts/native_float_probe.ps1 -Package dist/sora-portable-21
#
# What it does:
#   1. launches the packaged Sora.exe with its OWN data root (never the user's
#      %LOCALAPPDATA%\Sora) and with the WebView2 DevTools port enabled;
#   2. enumerates the app's OWN top-level windows and reads the real
#      WS_STYLE / WS_EXSTYLE / size / visibility of each;
#   3. asks the app to SHOW the float window from inside its own webview (the
#      Tauri command toggle_float_window over the DevTools protocol -- no mouse,
#      no wizard), and measures it again;
#   4. screenshots ONLY the float window's own rectangle (never the whole
#      desktop);
#   5. closes everything it started.
#
# Why a script and not a manual look: the float window's traits are native
# window flags, and "it looks frameless" is not a reading. The reading is the
# extended style word.
#
# NOTE: this file is ASCII-only on purpose -- Windows PowerShell 5.1 reads a
# .ps1 without a BOM as ANSI, so a non-ASCII path inside the script decodes
# into garbage (the same trap scripts/package_portable.py documents).
param(
  [string]$Package = "dist\sora-portable-21",
  [string]$Out = "dist\native-float-probe.txt",
  [int]$CdpPort = 9222
)

$ErrorActionPreference = "Continue"
"" | Out-File -FilePath $Out -Encoding utf8
function Say($t) { $t | Out-File -FilePath $Out -Append -Encoding utf8 }

if (-not (Test-Path (Join-Path $Package "Sora.exe"))) {
  Say "PACKAGE_NOT_FOUND: $Package"
  exit 1
}

$data = Join-Path $Package "test-data-native-probe"
New-Item -ItemType Directory -Force -Path $data | Out-Null
$env:SORA_DATA_ROOT = (Resolve-Path $data).Path
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = "--remote-debugging-port=$CdpPort"

Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class SoraProbe {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint processId);
  [DllImport("user32.dll", EntryPoint="GetWindowLongPtrW")] public static extern IntPtr GetWindowLongPtr(IntPtr h, int i);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
}
"@

function Read-Windows([int]$pid0) {
  $rows = [System.Collections.ArrayList]::Synchronized([System.Collections.ArrayList]::new())
  $target = $pid0
  $cb = [SoraProbe+EnumProc]{
    param($h, $l)
    $owner = 0
    [void][SoraProbe]::GetWindowThreadProcessId($h, [ref]$owner)
    if ($owner -eq $target) {
      $title = New-Object System.Text.StringBuilder 256
      [void][SoraProbe]::GetWindowTextW($h, $title, 256)
      $rect = New-Object SoraProbe+RECT
      [void][SoraProbe]::GetWindowRect($h, [ref]$rect)
      $ex = [SoraProbe]::GetWindowLongPtr($h, -20).ToInt64()
      $st = [SoraProbe]::GetWindowLongPtr($h, -16).ToInt64()
      [void]$rows.Add([pscustomobject]@{
        Title = $title.ToString()
        Visible = [SoraProbe]::IsWindowVisible($h)
        Size = "$($rect.Right - $rect.Left)x$($rect.Bottom - $rect.Top)"
        Rect = "$($rect.Left),$($rect.Top),$($rect.Right),$($rect.Bottom)"
        Style = $st
        Ex = $ex
      })
    }
    return $true
  }
  [void][SoraProbe]::EnumWindows($cb, [IntPtr]::Zero)
  return $rows
}

function Report([object[]]$rows, [string]$phase) {
  Say "--- $phase ---"
  foreach ($r in $rows) {
    if ($r.Title -eq "" -or $r.Title -like "MSCTFIME*" -or $r.Title -like "HintWnd*" -or $r.Title -like "Default IME*" -or $r.Title -like "Chatterfly*") { continue }
    $flags = @()
    if ($r.Ex -band 0x8) { $flags += "TOPMOST" }
    if ($r.Ex -band 0x20) { $flags += "CLICK_THROUGH" }
    if ($r.Ex -band 0x80) { $flags += "TOOLWINDOW(no taskbar)" }
    if ($r.Ex -band 0x40000) { $flags += "APPWINDOW(in taskbar)" }
    if ($r.Ex -band 0x80000) { $flags += "LAYERED" }
    $caption = if ($r.Style -band 0xC0000) { "CAPTION" } else { "NO_CAPTION" }
    Say ("TITLE=" + $r.Title + " | VISIBLE=" + $r.Visible + " | SIZE=" + $r.Size)
    Say ("   STYLE=0x{0:X8} EXSTYLE=0x{1:X8} | {2} | {3}" -f $r.Style, $r.Ex, $caption, ($flags -join ","))
  }
}

$stdout = "dist\native-float-probe-stdout.txt"
$stderr = "dist\native-float-probe-stderr.txt"
try {
  $proc = Start-Process -FilePath (Join-Path $Package "Sora.exe") -WorkingDirectory $Package -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
  Say "LAUNCHED pid=$($proc.Id) package=$Package"
  Start-Sleep -Seconds 16
  Report (Read-Windows $proc.Id) "hidden (at startup)"

  # Ask the app to show the float window from inside its own webview.
  $toggle = "scripts\native_float_toggle.mjs"
  if (Test-Path $toggle) {
    $env:SORA_CDP_PORT = "$CdpPort"
    & node $toggle *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
    Start-Sleep -Seconds 3
    Report (Read-Windows $proc.Id) "after toggle_float_window"
  } else {
    Say "TOGGLE_SCRIPT_MISSING: $toggle"
  }

  $rows = Read-Windows $proc.Id
  $float = $rows | Where-Object { $_.Size -eq "380x600" } | Select-Object -First 1
  if ($null -ne $float) {
    $parts = $float.Rect.Split(",")
    $x = [int]$parts[0]; $y = [int]$parts[1]
    $w = [int]$parts[2] - $x; $h = [int]$parts[3] - $y
    if ($w -gt 0 -and $h -gt 0) {
      $bmp = New-Object System.Drawing.Bitmap($w, $h)
      $g = [System.Drawing.Graphics]::FromImage($bmp)
      $g.CopyFromScreen($x, $y, 0, 0, $bmp.Size)
      $bmp.Save((Resolve-Path ".").Path + "\dist\native-float-shot.png", [System.Drawing.Imaging.ImageFormat]::Png)
      $g.Dispose(); $bmp.Dispose()
      Say "SHOT_SAVED dist\native-float-shot.png (float rect only)"
    }
  }
  Say "STDOUT_TAIL:"
  if (Test-Path $stdout) { Say ((Get-Content $stdout -Tail 8 | Out-String)) }
} catch {
  Say ("ERROR: " + $_.Exception.Message)
} finally {
  Get-Process | Where-Object { $_.ProcessName -like '*sora*' } | ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
  Say "STOPPED"
}
