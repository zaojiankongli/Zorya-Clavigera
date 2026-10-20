# P-06 native float probe: measure the REAL window behaviour of the packaged app.
#
# Usage (from the repo root):
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts/native_float_probe.ps1 -Package dist/sora-portable-22
#
# What it does, in order:
#   1. launches the packaged Sora.exe with its OWN data root (never the user's
#      %LOCALAPPDATA%\Sora) and with the WebView2 DevTools port enabled;
#   2. enumerates the app's OWN top-level windows and reads the real
#      WS_STYLE / WS_EXSTYLE / size / visibility of each;
#   3. asks the app to show the float window from inside its own webview
#      (scripts/native_float_drive.mjs -- no mouse, no wizard);
#   4. DRAGS the float by its handle with real Win32 mouse input and reads
#      whether the window actually moved, then puts it back;
#   5. turns click-through on and reads two things: the extended style, and
#      what WindowFromPoint returns at the middle of the float (a click-through
#      window is NOT under the cursor -- that is the user-visible property);
#   6. screenshots ONLY the float window's own rectangle (never the desktop);
#   7. closes everything it started.
#
# Why a script and not a manual look: the float window's traits are native
# window flags, and "it looks frameless" is not a reading. The reading is the
# extended style word.
#
# NOTE: this file is ASCII-only on purpose -- Windows PowerShell 5.1 reads a
# .ps1 without a BOM as ANSI, so a non-ASCII path inside the script decodes
# into garbage (the same trap scripts/package_portable.py documents).
param(
  [string]$Package = "dist\sora-portable-22",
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
  [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT p);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
  [DllImport("user32.dll")] public static extern uint SendInput(uint n, INPUT[] inputs, int size);
  [DllImport("user32.dll")] public static extern int GetSystemMetrics(int i);
  [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X; public int Y; }
  [StructLayout(LayoutKind.Sequential)] public struct MOUSEINPUT { public int dx; public int dy; public uint mouseData; public uint dwFlags; public uint time; public IntPtr dwExtraInfo; }
  [StructLayout(LayoutKind.Sequential)] public struct INPUT { public uint type; public MOUSEINPUT mi; }
  [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
}
"@

# The mouse helpers live in C#: building an array of a NESTED struct type from
# PowerShell fails ("Cannot find type [SoraProbe+INPUT[1]]"), and the absolute
# coordinate normalisation is easier to get right in one place.
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class SoraInput {
  const uint MOVE = 0x0001, LEFTDOWN = 0x0002, LEFTUP = 0x0004, ABSOLUTE = 0x8000;
  [StructLayout(LayoutKind.Sequential)] struct MOUSEINPUT { public int dx; public int dy; public uint mouseData; public uint dwFlags; public uint time; public IntPtr dwExtraInfo; }
  [StructLayout(LayoutKind.Sequential)] struct INPUT { public uint type; public MOUSEINPUT mi; }
  [DllImport("user32.dll")] static extern uint SendInput(uint n, INPUT[] inputs, int size);
  [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
  static void Send(uint flags, int dx, int dy) {
    INPUT[] inputs = new INPUT[1];
    inputs[0].type = 0;
    inputs[0].mi.dx = dx;
    inputs[0].mi.dy = dy;
    inputs[0].mi.dwFlags = flags;
    SendInput(1, inputs, Marshal.SizeOf(typeof(INPUT)));
  }
  // Screen coordinates directly, NOT the normalised 0..65535 form: the
  // normalised form is relative to the primary monitor and landed the cursor
  // 175 px off (measured), while SetCursorPos takes the same physical pixels
  // the window rects are in.
  public static void Move(int x, int y) { SetCursorPos(x, y); }
  public static void Left(bool down) { Send(down ? LEFTDOWN : LEFTUP, 0, 0); }
}
"@

# Physical pixels everywhere: window rects, cursor positions and WindowFromPoint
# must agree, or the drag lands somewhere else and the hit test reads the wrong
# window. PER_MONITOR_AWARE_V2 == -4.
[void][SoraProbe]::SetProcessDpiAwarenessContext([IntPtr](-4))

$MOUSEEVENTF_MOVE = 0x0001
$MOUSEEVENTF_LEFTDOWN = 0x0002
$MOUSEEVENTF_LEFTUP = 0x0004
$MOUSEEVENTF_ABSOLUTE = 0x8000

function Move-Mouse([int]$x, [int]$y) { [SoraInput]::Move($x, $y) }
function Click-Mouse([int]$down) { [SoraInput]::Left($down -ne 0) }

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
        Hwnd = $h
        Title = $title.ToString()
        Visible = [SoraProbe]::IsWindowVisible($h)
        Size = "$($rect.Right - $rect.Left)x$($rect.Bottom - $rect.Top)"
        Rect = "$($rect.Left),$($rect.Top),$($rect.Right),$($rect.Bottom)"
        Left = $rect.Left
        Top = $rect.Top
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
    Say ("TITLE=" + $r.Title + " | VISIBLE=" + $r.Visible + " | SIZE=" + $r.Size + " | RECT=" + $r.Rect)
    Say ("   STYLE=0x{0:X8} EXSTYLE=0x{1:X8} | {2}" -f $r.Style, $r.Ex, ($flags -join ","))
  }
}

# The float is found by its TITLE, not by its size: this probe is DPI-aware, so
# the rect is in physical pixels (380x600 logical at 150% scaling = 570x900).
# Matching the size would silently skip every measurement below.
$script:FloatTitle = [string][char]0x65E9 + [string][char]0x7A7A
function Float-Window([object[]]$rows) {
  return $rows | Where-Object { $_.Title -eq $script:FloatTitle } | Select-Object -First 1
}

$stdout = "dist\native-float-probe-stdout.txt"
$stderr = "dist\native-float-probe-stderr.txt"
try {
  $proc = Start-Process -FilePath (Join-Path $Package "Sora.exe") -WorkingDirectory $Package -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
  Say "LAUNCHED pid=$($proc.Id) package=$Package"
  Start-Sleep -Seconds 16
  Report (Read-Windows $proc.Id) "hidden (at startup)"

  $env:SORA_CDP_PORT = "$CdpPort"
  & node "scripts\native_float_drive.mjs" show *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
  Start-Sleep -Seconds 3
  $rows = Read-Windows $proc.Id
  Report $rows "after show"
  $float = Float-Window $rows

  if ($null -ne $float) {
    # --- hit test: is the float under the cursor? ---
    $cx = [int]($float.Left + [int](($float.Size -split "x")[0] / 2))
    $cy = [int]($float.Top + [int](($float.Size -split "x")[1] / 2))
    $under = [SoraProbe]::WindowFromPoint((New-Object SoraProbe+POINT -Property @{ X = $cx; Y = $cy }))
    # WindowFromPoint returns the DEEPEST window (the WebView2 child), so the
    # comparison has to be against the top-level ancestor -- otherwise the float
    # would always look like "not under the cursor".
    $underRoot = [SoraProbe]::GetAncestor($under, 2)
    Say ("HIT_TEST point=" + $cx + "," + $cy + " float_hwnd=" + $float.Hwnd + " under_cursor=" + $under + " under_root=" + $underRoot + " is_float=" + ($underRoot -eq $float.Hwnd))

    # --- drag: real mouse input on the drag handle ---
    $handleLine = (& node "scripts\native_float_drive.mjs" handle *>&1 | Select-String -Pattern "HANDLE").ToString()
    Say ("HANDLE_LINE " + $handleLine)
    if ($handleLine -match '\{"x":([0-9.]+),"y":([0-9.]+).*?"dpr":([0-9.]+)') {
      $rx = [double]$Matches[1]
      $ry = [double]$Matches[2]
      $dpr = [double]$Matches[3]
      $hx = [int]($float.Left + $rx * $dpr)
      $hy = [int]($float.Top + $ry * $dpr)
      $before = Float-Window (Read-Windows $proc.Id)
      Say ("DRAG_START handle_screen=" + $hx + "," + $hy + " before_rect=" + $before.Rect)
      $cursor = New-Object SoraProbe+POINT
      [void][SoraProbe]::GetCursorPos([ref]$cursor)
      Say ("CURSOR_BEFORE " + $cursor.X + "," + $cursor.Y)
      $handleUnder = [SoraProbe]::WindowFromPoint((New-Object SoraProbe+POINT -Property @{ X = $hx; Y = $hy }))
      $handleRoot = [SoraProbe]::GetAncestor($handleUnder, 2)
      Say ("HIT_TEST_HANDLE point=" + $hx + "," + $hy + " under_root=" + $handleRoot + " float_hwnd=" + $before.Hwnd + " is_float=" + ($handleRoot -eq $before.Hwnd))
      & node "scripts\native_float_drive.mjs" watch-drag *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
      Move-Mouse $hx $hy
      Start-Sleep -Milliseconds 300
      $moved = New-Object SoraProbe+POINT
      [void][SoraProbe]::GetCursorPos([ref]$moved)
      Say ("CURSOR_AFTER_MOVE " + $moved.X + "," + $moved.Y)
      Click-Mouse $true
      Start-Sleep -Milliseconds 300
      Move-Mouse ($hx + 120) ($hy + 80)
      Start-Sleep -Milliseconds 400
      Move-Mouse ($hx + 140) ($hy + 90)
      Start-Sleep -Milliseconds 400
      Click-Mouse $false
      Start-Sleep -Milliseconds 600
      $after = Float-Window (Read-Windows $proc.Id)
      Say ("DRAG_AFTER  after_rect=" + $after.Rect + " before_rect=" + $before.Rect)
      & node "scripts\native_float_drive.mjs" drag-events *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
      & node "scripts\native_float_drive.mjs" start-drag *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
      [void][SoraProbe]::SetCursorPos($cursor.X, $cursor.Y)
    }

    # --- click-through: the style bit AND the user-visible property ---
    & node "scripts\native_float_drive.mjs" click-through *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
    Start-Sleep -Seconds 3
    $rows2 = Read-Windows $proc.Id
    Report $rows2 "after click-through"
    $float2 = Float-Window $rows2
    if ($null -ne $float2) {
      $cx2 = [int]($float2.Left + [int](($float2.Size -split "x")[0] / 2))
      $cy2 = [int]($float2.Top + [int](($float2.Size -split "x")[1] / 2))
      $under2 = [SoraProbe]::WindowFromPoint((New-Object SoraProbe+POINT -Property @{ X = $cx2; Y = $cy2 }))
      $underRoot2 = [SoraProbe]::GetAncestor($under2, 2)
      Say ("HIT_TEST_CLICK_THROUGH point=" + $cx2 + "," + $cy2 + " float_hwnd=" + $float2.Hwnd + " under_cursor=" + $under2 + " under_root=" + $underRoot2 + " is_float=" + ($underRoot2 -eq $float2.Hwnd))
    }
    & node "scripts\native_float_drive.mjs" click-through-off *>&1 | Out-File -FilePath $Out -Append -Encoding utf8

    # --- screenshot of the float rect only ---
    $rows3 = Read-Windows $proc.Id
    $float3 = Float-Window $rows3
    if ($null -ne $float3) {
      $parts = $float3.Rect.Split(",")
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
  }
  Say "STDOUT_TAIL:"
  if (Test-Path $stdout) { Say ((Get-Content $stdout -Tail 8 | Out-String)) }
  Say "STDERR_TAIL:"
  if (Test-Path $stderr) { Say ((Get-Content $stderr -Tail 8 | Out-String)) }
} catch {
  Say ("ERROR: " + $_.Exception.Message)
} finally {
  Get-Process | Where-Object { $_.ProcessName -like '*sora*' } | ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
  Say "STOPPED"
}
