; =========================================================================
; Callrizer Windows NSIS Installer Script
; Version: 0.7.4
; =========================================================================

!include "MUI2.nsh"
!include "FileFunc.nsh"

; General Definitions
!define PRODUCT_NAME "Callrizer"
!define PRODUCT_VERSION "0.7.4"
!define PRODUCT_PUBLISHER "Callrizer Open Source"
!define PRODUCT_WEB_SITE "https://github.com/callrizer/callrizer"
!define PRODUCT_DIR_REGKEY "Software\Microsoft\Windows\CurrentVersion\App Paths\Callrizer.exe"
!define PRODUCT_UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${PRODUCT_NAME}"

Name "${PRODUCT_NAME} ${PRODUCT_VERSION}"
OutFile "..\..\dist\installer\Callrizer-Setup-${PRODUCT_VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\Callrizer"
InstallDirRegKey HKCU "${PRODUCT_DIR_REGKEY}" ""
ShowInstDetails show
ShowUnInstDetails show
RequestExecutionLevel user

; Interface Configuration
!define MUI_ABORTWARNING
!define MUI_ICON "icons\icon.ico"
!define MUI_UNICON "icons\icon.ico"

; Installer Pages
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\Callrizer.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Launch Callrizer now"
!insertmacro MUI_PAGE_FINISH

; Uninstaller Pages
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

; Languages
!insertmacro MUI_LANGUAGE "English"

Section "MainSection" SEC01
  SetOutPath "$INSTDIR"
  SetOverwrite try

  ; Install frontend and resources
  File /r "..\dist\*.*"

  ; Install backend
  SetOutPath "$INSTDIR\resources\callrizer-backend"
  File /r "..\..\backend\dist\callrizer-backend\*.*"

  ; Shortcuts
  SetOutPath "$INSTDIR"
  CreateDirectory "$SMPROGRAMS\Callrizer"
  CreateShortcut "$SMPROGRAMS\Callrizer\Callrizer.lnk" "$INSTDIR\Callrizer.exe" "" "$INSTDIR\icons\icon.ico" 0
  CreateShortcut "$SMPROGRAMS\Callrizer\Uninstall.lnk" "$INSTDIR\uninstall.exe"
  CreateShortcut "$DESKTOP\Callrizer.lnk" "$INSTDIR\Callrizer.exe" "" "$INSTDIR\icons\icon.ico" 0
SectionEnd

Section -Post
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "${PRODUCT_DIR_REGKEY}" "" "$INSTDIR\Callrizer.exe"
  WriteRegStr HKCU "${PRODUCT_UNINST_KEY}" "DisplayName" "$(^Name)"
  WriteRegStr HKCU "${PRODUCT_UNINST_KEY}" "UninstallString" "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "${PRODUCT_UNINST_KEY}" "DisplayIcon" "$INSTDIR\icons\icon.ico"
  WriteRegStr HKCU "${PRODUCT_UNINST_KEY}" "DisplayVersion" "${PRODUCT_VERSION}"
  WriteRegStr HKCU "${PRODUCT_UNINST_KEY}" "Publisher" "${PRODUCT_PUBLISHER}"
  WriteRegStr HKCU "${PRODUCT_UNINST_KEY}" "URLInfoAbout" "${PRODUCT_WEB_SITE}"
SectionEnd

Function un.onUninstSuccess
  HideWindow
  MessageBox MB_ICONINFORMATION|MB_OK "$(^Name) was successfully removed from your computer."
FunctionEnd

Section Uninstall
  ; Remove shortcuts
  Delete "$DESKTOP\Callrizer.lnk"
  Delete "$SMPROGRAMS\Callrizer\Callrizer.lnk"
  Delete "$SMPROGRAMS\Callrizer\Uninstall.lnk"
  RMDir "$SMPROGRAMS\Callrizer"

  ; Remove installed files
  RMDir /r "$INSTDIR\resources\callrizer-backend"
  RMDir /r "$INSTDIR"

  ; Remove registry keys
  DeleteRegKey HKCU "${PRODUCT_UNINST_KEY}"
  DeleteRegKey HKCU "${PRODUCT_DIR_REGKEY}"
  SetAutoClose true
SectionEnd

