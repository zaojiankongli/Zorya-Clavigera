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

Name "${PRODUCT_NAME} ${PRODUCT_VERSION}"
OutFile "Sora-Setup-probe.exe"
InstallDir "$LOCALAPPDATA\${PRODUCT_NAME}\app"
RequestExecutionLevel user
Unicode true

Page directory
Page instfiles

Section "Install"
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
