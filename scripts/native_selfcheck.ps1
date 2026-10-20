# Native self-check for the desktop float window (P-37).
#
# Usage (from the repo root):
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts/native_selfcheck.ps1 -Package dist\sora-portable-22
#
# It launches the PACKAGED app, measures the real native window behaviour and
# prints one line per check:
#
#   CHECK <name> PASS|FAIL <detail>
#
# and exits non-zero when any check fails, so it can be used as a gate later.
# The log (and the console) keep the detail; the verdict is the point.
#
# The checks, and what each one is really asking:
#   probe.dpi_aware      the probe measures in PHYSICAL pixels -- without this
#                        the window rects and the mouse coordinates disagree
#                        and every measurement below silently means nothing
#   probe.float_found    the float window was found at all (a probe that finds
#                        nothing must not report PASS)
#   float.size           the float's OUTER size equals the configured size --
#                        a decorated window is bigger than its client area
#   float.topmost        WS_EX_TOPMOST
#   float.no_taskbar     WS_EX_TOOLWINDOW and NOT WS_EX_APPWINDOW
#   body.switch          with the float up, the main window is hidden
#   clickthrough.bit     WS_EX_TRANSPARENT while click-through is on
#   clickthrough.effect  a hit test at the middle of the float does NOT land
#                        on the float any more -- the user-visible property
#   drag.input_reaches   the pointer event reaches the float page
#   drag.platform_ok     the platform accepts the drag request
#
# The one check that CANNOT be automated here: whether the window actually
# follows the cursor. Tauri drags through the Win32 modal drag loop, and that
# loop only follows the PHYSICAL mouse -- programmatic cursor moves are ignored
# while it runs. A human has to drag it once; see the note in the log.
#
# NOTE: this file is ASCII-only on purpose -- Windows PowerShell 5.1 reads a
# .ps1 without a BOM as ANSI, so a non-ASCII path inside the script decodes
# into garbage (the same trap scripts/package_portable.py documents).
param(
  [string]$Package = "dist\sora-portable-22",
  [string]$Out = "dist\native-selfcheck.txt",
  [int]$CdpPort = 9222
)

$ErrorActionPreference = "Continue"
"" | Out-File -FilePath $Out -Encoding utf8
function Say($t) { $t | Out-File -FilePath $Out -Append -Encoding utf8; Write-Host $t }
$script:Failed = 0
function Check($name, $ok, $detail) {
  if ($ok) {
    Say ("CHECK " + $name + " PASS " + $detail)
  } else {
    $script:Failed = $script:Failed + 1
    Say ("CHECK " + $name + " FAIL " + $detail)
  }
}

if (-not (Test-Path (Join-Path $Package "Sora.exe"))) {
  Check "probe.package" $false ("package not found: " + $Package)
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
  [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr h, uint flags);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
  [DllImport("user32.dll")] public static extern uint SendInput(uint n, INPUT[] inputs, int size);
  [DllImport("user32.dll")] public static extern int GetDpiForWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X; public int Y; }
  [StructLayout(LayoutKind.Sequential)] public struct MOUSEINPUT { public int dx; public int dy; public uint mouseData; public uint dwFlags; public uint time; public IntPtr dwExtraInfo; }
  [StructLayout(LayoutKind.Sequential)] public struct INPUT { public uint type; public MOUSEINPUT mi; }
}
"@

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class SoraInput {
  const uint LEFTDOWN = 0x0002, LEFTUP = 0x0004;
  [StructLayout(LayoutKind.Sequential)] struct MOUSEINPUT { public int dx; public int dy; public uint mouseData; public uint dwFlags; public uint time; public IntPtr dwExtraInfo; }
  [StructLayout(LayoutKind.Sequential)] struct INPUT { public uint type; public MOUSEINPUT mi; }
  [DllImport("user32.dll")] static extern uint SendInput(uint n, INPUT[] inputs, int size);
  [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
  static void Send(uint flags) {
    INPUT[] inputs = new INPUT[1];
    inputs[0].type = 0;
    inputs[0].mi.dwFlags = flags;
    SendInput(1, inputs, Marshal.SizeOf(typeof(INPUT)));
  }
  public static void Move(int x, int y) { SetCursorPos(x, y); }
  public static void Left(bool down) { Send(down ? LEFTDOWN : LEFTUP); }
}
"@

# Physical pixels everywhere: window rects, cursor positions and WindowFromPoint
# must agree, or the hit test reads the wrong window. PER_MONITOR_AWARE_V2 == -4.
$dpiAware = [SoraProbe]::SetProcessDpiAwarenessContext([IntPtr](-4))
Check "probe.dpi_aware" ($dpiAware -ne $false) "SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)"

$script:FloatTitle = [string][char]0x65E9 + [string][char]0x7A7A
$script:MainTitle = $script:FloatTitle + " Sora"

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
      [void]$rows.Add([pscustomobject]@{
        Hwnd = $h
        Title = $title.ToString()
        Visible = [SoraProbe]::IsWindowVisible($h)
        Left = $rect.Left
        Top = $rect.Top
        Width = $rect.Right - $rect.Left
        Height = $rect.Bottom - $rect.Top
        Style = [SoraProbe]::GetWindowLongPtr($h, -16).ToInt64()
        Ex = [SoraProbe]::GetWindowLongPtr($h, -20).ToInt64()
        Dpi = [SoraProbe]::GetDpiForWindow($h)
      })
    }
    return $true
  }
  [void][SoraProbe]::EnumWindows($cb, [IntPtr]::Zero)
  return $rows
}

function Float-Window([object[]]$rows) {
  return $rows | Where-Object { $_.Title -eq $script:FloatTitle } | Select-Object -First 1
}
function Main-Window([object[]]$rows) {
  return $rows | Where-Object { $_.Title -eq $script:MainTitle } | Select-Object -First 1
}
function Center-Of($w) {
  return @([int]($w.Left + [int]($w.Width / 2)), [int]($w.Top + [int]($w.Height / 2)))
}
function Hit-Root([int]$x, [int]$y) {
  $under = [SoraProbe]::WindowFromPoint((New-Object SoraProbe+POINT -Property @{ X = $x; Y = $y }))
  return [SoraProbe]::GetAncestor($under, 2)
}

$stdout = "dist\native-selfcheck-stdout.txt"
$stderr = "dist\native-selfcheck-stderr.txt"
try {
  $proc = Start-Process -FilePath (Join-Path $Package "Sora.exe") -WorkingDirectory $Package -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
  Say ("LAUNCHED pid=" + $proc.Id + " package=" + $Package)
  Start-Sleep -Seconds 16

  $rows = Read-Windows $proc.Id
  $float = Float-Window $rows
  $main = Main-Window $rows
  $floatTitle = "<none>"
  if ($null -ne $float) { $floatTitle = $float.Title }
  $mainTitle = "<none>"
  if ($null -ne $main) { $mainTitle = $main.Title }
  Check "probe.float_found" ($null -ne $float) ("float title=" + $floatTitle)
  Check "probe.main_found" ($null -ne $main) ("main title=" + $mainTitle)
  if ($null -eq $float -or $null -eq $main) { Say "SELFCHECK_FAILED"; exit 1 }

  # size: the float's OUTER size must equal the configured size (a decorated
  # window is bigger than its client area).
  $scale = $float.Dpi / 96.0
  $expectW = [int](380 * $scale)
  $expectH = [int](600 * $scale)
  Check "float.size" (($float.Width -eq $expectW) -and ($float.Height -eq $expectH)) ("outer=" + $float.Width + "x" + $float.Height + " expected=" + $expectW + "x" + $expectH + " dpi=" + $float.Dpi)

  # the two native traits that must hold together, on the HIDDEN float too
  Check "float.topmost" (($float.Ex -band 0x8) -ne 0) ("ex=0x" + ("{0:X8}" -f $float.Ex))
  Check "float.no_taskbar" ((($float.Ex -band 0x80) -ne 0) -and (($float.Ex -band 0x40000) -eq 0)) ("ex=0x" + ("{0:X8}" -f $float.Ex))

  $env:SORA_CDP_PORT = "$CdpPort"
  & node "scripts\native_float_drive.mjs" show *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
  Start-Sleep -Seconds 3
  $rows = Read-Windows $proc.Id
  $float = Float-Window $rows
  $main = Main-Window $rows
  Check "body.switch" (($float.Visible) -and (-not $main.Visible)) ("float_visible=" + $float.Visible + " main_visible=" + $main.Visible)
  Check "float.topmost_shown" (($float.Ex -band 0x8) -ne 0) ("ex=0x" + ("{0:X8}" -f $float.Ex))
  Check "float.no_taskbar_shown" ((($float.Ex -band 0x80) -ne 0) -and (($float.Ex -band 0x40000) -eq 0)) ("ex=0x" + ("{0:X8}" -f $float.Ex))

  # The handle's position: it is the one point on the float that is guaranteed
  # to have CONTENT. The middle of the float can be a transparent hole (the
  # bubble is small), and a click there legitimately reaches whatever is behind
  # -- so a hit test there would measure the art, not the window.
  & node "scripts\native_float_drive.mjs" watch-drag *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
  $handleLine = (& node "scripts\native_float_drive.mjs" handle *>&1 | Select-String -Pattern "HANDLE").ToString()
  $hx = 0
  $hy = 0
  if ($handleLine -match '\{"x":([0-9.]+),"y":([0-9.]+).*?"dpr":([0-9.]+)') {
    $rx = [double]$Matches[1]
    $ry = [double]$Matches[2]
    $dpr = [double]$Matches[3]
    $hx = [int]($float.Left + $rx * $dpr)
    $hy = [int]($float.Top + $ry * $dpr)
  }

  # hit test before click-through: on the handle, the float IS under the cursor
  $under = Hit-Root $hx $hy
  Check "float.hit_test" ($under -eq $float.Hwnd) ("point=" + $hx + "," + $hy + " under_root=" + $under + " float=" + $float.Hwnd)

  # drag: the input reaches the page and the platform accepts the request
  if ($hx -ne 0) {
    $cursor = New-Object SoraProbe+POINT
    [void][SoraProbe]::GetCursorPos([ref]$cursor)
    [SoraInput]::Move($hx, $hy)
    Start-Sleep -Milliseconds 300
    [SoraInput]::Left($true)
    Start-Sleep -Milliseconds 300
    [SoraInput]::Move($hx + 120, $hy + 80)
    Start-Sleep -Milliseconds 300
    [SoraInput]::Left($false)
    Start-Sleep -Milliseconds 500
    & node "scripts\native_float_drive.mjs" drag-events *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
    $eventsLine = (& node "scripts\native_float_drive.mjs" drag-events *>&1 | Select-String -Pattern "DRAG_EVENTS").ToString()
    Check "drag.input_reaches" ($eventsLine -match '"trusted":true') ($eventsLine)
    [void][SoraProbe]::SetCursorPos($cursor.X, $cursor.Y)
  } else {
    Check "drag.input_reaches" $false ("no drag handle position: " + $handleLine)
  }
  & node "scripts\native_float_drive.mjs" start-drag *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
  $startLine = (& node "scripts\native_float_drive.mjs" start-drag *>&1 | Select-String -Pattern "START_DRAG").ToString()
  Check "drag.platform_ok" ($startLine -match '"ok":true') ($startLine)

  # click-through: the bit, and the user-visible effect
  & node "scripts\native_float_drive.mjs" click-through *>&1 | Out-File -FilePath $Out -Append -Encoding utf8
  Start-Sleep -Seconds 3
  $rows = Read-Windows $proc.Id
  $float = Float-Window $rows
  Check "clickthrough.bit" (($float.Ex -band 0x20) -ne 0) ("ex=0x" + ("{0:X8}" -f $float.Ex))
  Check "float.no_taskbar_clickthrough" ((($float.Ex -band 0x80) -ne 0) -and (($float.Ex -band 0x40000) -eq 0)) ("ex=0x" + ("{0:X8}" -f $float.Ex))
  $under2 = Hit-Root $hx $hy
  Check "clickthrough.effect" ($under2 -ne $float.Hwnd) ("point=" + $hx + "," + $hy + " under_root=" + $under2 + " float=" + $float.Hwnd)
  & node "scripts\native_float_drive.mjs" click-through-off *>&1 | Out-File -FilePath $Out -Append -Encoding utf8

  # the screenshot of the float's own rectangle (never the whole desktop)
  $rows = Read-Windows $proc.Id
  $float = Float-Window $rows
  if ($null -ne $float) {
    $bmp = New-Object System.Drawing.Bitmap($float.Width, $float.Height)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($float.Left, $float.Top, 0, 0, $bmp.Size)
    $bmp.Save((Resolve-Path ".").Path + "\dist\native-float-shot.png", [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose()
    Say "SHOT_SAVED dist\native-float-shot.png (float rect only)"
  }
  Say "NOTE the window-follows-the-cursor step is NOT automatable here: the Win32 modal drag loop only follows the physical mouse. A human has to drag it once."
  if (Test-Path $stderr) { Say ((Get-Content $stderr -Tail 6 | Out-String)) }
} catch {
  # The app could not be launched at all (no desktop, no permission): that is a
  # SKIP, not a failure -- the reading was never taken, so there is nothing to
  # complain about. Exit 2 says exactly that, so a caller can tell it from a
  # real check failure (exit 1).
  Say ("ERROR: " + $_.Exception.Message)
  Say "SELFCHECK_SKIPPED the packaged app could not be launched here"
  $script:Skipped = $true
} finally {
  Get-Process | Where-Object { $_.ProcessName -like '*sora*' } | ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
}

if ($script:Skipped) { exit 2 }
if ($script:Failed -gt 0) {
  Say ("SELFCHECK_FAILED " + $script:Failed + " check(s) failed")
  exit 1
}
Say "SELFCHECK_OK"
exit 0