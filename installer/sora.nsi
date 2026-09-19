; Sora NSIS probe installer (current-user)
; Build: powershell -File installer\assemble_probe.ps1
;   (assembles dist\sora-nsis-probe then calls makensis)
; Layout: app binaries -> %LOCALAPPDATA%\Sora\app
;         user data    -> %LOCALAPPDATA%\Sora\data (never touched by uninstall)
; This is an M5 packaging probe — not a signed production installer.

!ifndef PRODUCT_NAME
  !define PRODUCT_NAME "Sora"
!endif
!ifndef PRODUCT_VERSION
  !define PRODUCT_VERSION "0.1.0"
!endif
!ifndef INSTALL_ROOT
  !define INSTALL_ROOT "..\dist\sora-nsis-probe"
!endif
!ifndef WEBVIEW2_BOOTSTRAP_URL
  ; Evergreen WebView2 runtime bootstrapper (Microsoft)
  !define WEBVIEW2_BOOTSTRAP_URL "https://go.microsoft.com/fwlink/?LinkId=2124703"
!endif

Name "${PRODUCT_NAME} ${PRODUCT_VERSION}"
OutFile "Sora-Setup-probe.exe"
InstallDir "$LOCALAPPDATA\${PRODUCT_NAME}\app"
RequestExecutionLevel user
Unicode true

Page directory
Page instfiles

!include "LogicLib.nsh"

Section "Install"
  ; WebView2 runtime check (M5: online bootstrapper when missing).
  ; Machine-wide (HKLM WOW64) and per-user (HKCU) installs both satisfy the app.
  ClearErrors
  ReadRegStr $0 HKLM "SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ReadRegStr $1 HKCU "Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ${If} $0 == ""
  ${AndIf} $1 == ""
    DetailPrint "WebView2 runtime not found; downloading bootstrapper (online)..."
    nsExec::ExecToLog `powershell -NoProfile -ExecutionPolicy Bypass -Command "Invoke-WebRequest -Uri '${WEBVIEW2_BOOTSTRAP_URL}' -OutFile '$TEMP\MicrosoftEdgeWebview2Setup.exe'"`
    Pop $2
    ${If} $2 == 0
      ExecWait '"$TEMP\MicrosoftEdgeWebview2Setup.exe" /silent /install' $2
      DetailPrint "WebView2 bootstrapper exit: $2"
      Delete "$TEMP\MicrosoftEdgeWebview2Setup.exe"
    ${Else}
      DetailPrint "WebView2 bootstrapper download failed ($2); app will show its own guidance."
    ${EndIf}
  ${Else}
    DetailPrint "WebView2 runtime present (pv=$0$1)"
  ${EndIf}

  SetOutPath "$INSTDIR"
  ; Application binaries only. User data stays in %LOCALAPPDATA%\Sora\data etc.
  File /r "${INSTALL_ROOT}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall-sora.exe"
  CreateDirectory "$SMPROGRAMS\${PRODUCT_NAME}"
  CreateShortCut "$SMPROGRAMS\${PRODUCT_NAME}\${PRODUCT_NAME}.lnk" "$INSTDIR\sora-shell.exe"
SectionEnd

Section "Uninstall"
  Delete "$INSTDIR\Uninstall-sora.exe"
  RMDir /r "$INSTDIR"
  Delete "$SMPROGRAMS\${PRODUCT_NAME}\${PRODUCT_NAME}.lnk"
  RMDir "$SMPROGRAMS\${PRODUCT_NAME}"
  ; Intentionally does NOT delete $LOCALAPPDATA\Sora\data (user data policy).
  ; Also intentionally does NOT delete $LOCALAPPDATA\Sora\backups.
SectionEnd
