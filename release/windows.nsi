Unicode true
RequestExecutionLevel user
!if "${MODE}" == "install"
  !ifndef SIGN_PYTHON
    !error "SIGN_PYTHON is required for install"
  !endif
  !ifndef NOTICES
    !error "NOTICES is required for install"
  !endif
  !system '"${SIGN_PYTHON}" -I -B "windows_sign.py" verify "${BUNDLE}\payload\netdoctor-desktop.exe" "${TOOLS}\nd-update.exe" "${TOOLS}\nd-model.exe"' = 0
  !uninstfinalize '"${SIGN_PYTHON}" -I -B "windows_sign.py" sign "%1"' = 0
  !finalize '"${SIGN_PYTHON}" -I -B "windows_sign.py" sign "%1"' = 0
!else if "${MODE}" != "test"
  !error "MODE must be test or install"
!endif
SetCompressor /SOLID zlib
Name "NetDoctor"
Caption "Установка NetDoctor"
InstallDir "$LOCALAPPDATA\Programs\NetDoctor"
OutFile "${OUTPUT}"
Icon "${ICON}"
UninstallIcon "${ICON}"
BrandingText "NetDoctor 0.2.0"
ShowInstDetails show
ShowUninstDetails show
!include "MUI2.nsh"
!include "x64.nsh"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Проверка домашней связи"
!define MUI_WELCOMEPAGE_TEXT "Закройте NetDoctor перед обновлением. Установка доступна для текущего пользователя. При первом запуске сбор выключен. Для передачи отчёта потребуется отдельное согласие."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"
!define RUNTIME "Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
!define RECORD "Software\Microsoft\Windows\CurrentVersion\Uninstall\NetDoctor"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "Нужна 64-разрядная версия Windows." /SD IDOK
    Abort
  ${EndIf}
  SetRegView 32
  ReadRegStr $0 HKLM "${RUNTIME}" "pv"
  ${If} $0 == ""
  ${OrIf} $0 == "0.0.0.0"
    ReadRegStr $0 HKCU "${RUNTIME}" "pv"
    ${If} $0 == ""
    ${OrIf} $0 == "0.0.0.0"
      MessageBox MB_OK|MB_ICONSTOP "Установите Microsoft Edge WebView2 Runtime с сайта Microsoft и повторите установку." /SD IDOK
      Abort
    ${EndIf}
  ${EndIf}
FunctionEnd

Section "NetDoctor"
  SetShellVarContext current
  InitPluginsDir
  SetOutPath "$PLUGINSDIR\candidate"
  File /r "${BUNDLE}\*"
  SetOutPath "$INSTDIR"
  File "${TOOLS}\nd-update.exe"
  File "${TOOLS}\nd-model.exe"
!ifdef NOTICES
  File /oname=ThirdPartyNotices.txt "${NOTICES}"
!endif
  File /oname=NetDoctor.ico "${ICON}"
  ClearErrors
  ExecWait '"$INSTDIR\nd-update.exe" ${MODE} "$INSTDIR\versions" "$PLUGINSDIR\candidate"' $0
  IfErrors failed
  IntCmp $0 0 success
  failed:
    MessageBox MB_OK|MB_ICONSTOP "Не удалось активировать выпуск. Проверьте подпись, доступность версии и запущенные копии приложения." /SD IDOK
    SetErrorLevel 1
    Abort
  success:
    SetRegView 64
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    CreateShortcut "$SMPROGRAMS\NetDoctor.lnk" "$INSTDIR\nd-update.exe" 'run "$INSTDIR\versions"' "$INSTDIR\NetDoctor.ico"
    WriteRegStr HKCU "${RECORD}" "DisplayName" "NetDoctor"
    WriteRegStr HKCU "${RECORD}" "DisplayVersion" "0.2.0"
    WriteRegStr HKCU "${RECORD}" "DisplayIcon" "$INSTDIR\NetDoctor.ico"
    WriteRegStr HKCU "${RECORD}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${RECORD}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegDWORD HKCU "${RECORD}" "NoModify" 1
    WriteRegDWORD HKCU "${RECORD}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  SetRegView 64
  StrCpy $1 "keep-history"
  MessageBox MB_YESNO|MB_DEFBUTTON2|MB_ICONQUESTION "Удалить и локальную историю? Сохранённые подтверждения тоже исчезнут. Удалите облачные копии из приложения заранее." /SD IDNO IDNO proceed
  StrCpy $1 "erase-history"
  proceed:
    ClearErrors
    ExecWait '"$INSTDIR\nd-update.exe" remove "$INSTDIR\versions" $1' $0
    IfErrors failed
    IntCmp $0 0 success
  failed:
    MessageBox MB_OK|MB_ICONSTOP "Не удалось завершить удаление. Закройте приложение, проверьте файлы поставки и повторите попытку." /SD IDOK
    SetErrorLevel 1
    Abort
  success:
    Delete "$SMPROGRAMS\NetDoctor.lnk"
    DeleteRegKey HKCU "${RECORD}"
    Delete "$INSTDIR\nd-update.exe"
    Delete "$INSTDIR\nd-model.exe"
    Delete "$INSTDIR\ThirdPartyNotices.txt"
    Delete "$INSTDIR\NetDoctor.ico"
    Delete "$INSTDIR\versions\updating.lock"
    RMDir "$INSTDIR\versions"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
SectionEnd
