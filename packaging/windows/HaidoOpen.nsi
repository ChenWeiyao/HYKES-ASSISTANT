; NSIS 3 + Python 3.12. Compile with makensis /INPUTCHARSET UTF8 HaidoOpen.nsi.
; Silent test: /S /NODESKTOP /NOSTARTMENU /D=absolute path (last, no quotes)
; Update extraction: /S /STAGE (requires a new payload folder next to this installer)
Unicode true
RequestExecutionLevel user
ManifestDPIAware true
SetCompressor /SOLID lzma
SetCompressorDictSize 16

!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "Sections.nsh"
!include "x64.nsh"
!include "Win\COM.nsh"

!ifndef DIST
  !define DIST "..\..\dist"
!endif
!define VERSION "1.0.10"
!define PRODUCT "海斗助手"
!define OLD_LINK "海斗助手（开箱版）.lnk"
!define MENU_LINK "$SMPROGRAMS\${PRODUCT}\${PRODUCT}.lnk"
!define DESKTOP_LINK "$DESKTOP\${PRODUCT}.lnk"
!define REGKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\HaidoAssistantOpen"
!define MUI_ICON "..\..\data\haidou.ico"
!define MUI_UNICON "..\..\data\haidou.ico"
!define MUI_ABORTWARNING

; Generate the exact file list at compile time. No runtime Python is needed.
!tempfile MANIFEST
!system 'python.exe -I -X utf8 "nsis_payload.py" "${DIST}\HaidoOpen" "${MANIFEST}"' = 0
!include "${MANIFEST}"
!delfile "${MANIFEST}"

Name "${PRODUCT}"
OutFile "${DIST}\Haido-Setup-${VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\HaidoOpen"
InstallDirRegKey HKCU "${REGKEY}" "InstallLocation"
BrandingText "${PRODUCT}   ${VERSION}"
VIProductVersion "1.0.10.0"
VIAddVersionKey "ProductName" "${PRODUCT}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "${PRODUCT} 安装程序"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "© ChenWeiyao"

!define MUI_COMPONENTSPAGE_NODESC
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TEXT "${PRODUCT}已安装。可从开始菜单或安装目录启动应用。$\r$\n$\r$\n首次启动可选择是否开机自启。单击托盘魄罗图标打开主窗口。"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

; 只读核对快捷方式，不解析失效目标、不搜索磁盘。$4 返回是否属于当前安装。
; 使用原始路径，即使已移除主程序也能在卸载时核对。$0 至 $3 为临时变量。
!macro DefineOpenLinkCheck PREFIX
Function ${PREFIX}CheckOpenLink
  Pop $3
  StrCpy $4 0
  ${If} ${FileExists} "$3"
    !insertmacro ComHlpr_CreateInProcInstance ${CLSID_ShellLink} ${IID_IShellLink} r0 ""
    ${If} $0 P<> 0
      ${IUnknown::QueryInterface} $0 '("${IID_IPersistFile}",.r1)'
      ${If} $1 P<> 0
        ${IPersistFile::Load} $1 '(r3,${STGM_READ}).r2'
        ${If} $2 == 0
          ${IShellLink::GetPath} $0 '(.r3,${NSIS_MAX_STRLEN},0,4).r2'
          ${If} $2 == 0
          ${AndIf} $3 == "$INSTDIR\HaidoOpen.exe"
            StrCpy $4 1
          ${EndIf}
        ${EndIf}
        ${IUnknown::Release} $1 ""
      ${EndIf}
      ${IUnknown::Release} $0 ""
    ${EndIf}
  ${EndIf}
FunctionEnd
!macroend
!insertmacro DefineOpenLinkCheck ""
!insertmacro DefineOpenLinkCheck "un."

; 旧安装器只登记旧文件名的所有权。保留用户自建的同名链接。
!macro MigrateOpenLink KEY OLD NEW
  ReadRegDWORD $4 HKCU "${REGKEY}" "${KEY}"
  ${If} $4 == 1
    Push "${OLD}"
    Call CheckOpenLink
    ${If} $4 == 1
      ${IfNot} ${FileExists} "${NEW}"
        ${GetParent} "${NEW}" $0
        CreateDirectory "$0"
        ClearErrors
        Rename "${OLD}" "${NEW}"
        ${IfNot} ${Errors}
          WriteRegDWORD HKCU "${REGKEY}" "Open${KEY}" 1
          DeleteRegValue HKCU "${REGKEY}" "${KEY}"
        ${EndIf}
      ${Else}
        ; 仅当新旧入口均指向本安装目录时才移除重复的旧入口。
        Push "${NEW}"
        Call CheckOpenLink
        ${If} $4 == 1
          Delete "${OLD}"
          ${IfNot} ${FileExists} "${OLD}"
            DeleteRegValue HKCU "${REGKEY}" "${KEY}"
          ${EndIf}
        ${EndIf}
      ${EndIf}
    ${EndIf}
  ${EndIf}
!macroend

!macro CreateOpenLink KEY LINK
  ${IfNot} ${FileExists} "${LINK}"
    ClearErrors
    CreateShortcut "${LINK}" "$INSTDIR\HaidoOpen.exe"
    ${IfNot} ${Errors}
      WriteRegDWORD HKCU "${REGKEY}" "Open${KEY}" 1
    ${EndIf}
  ${EndIf}
!macroend

!macro RemoveOpenLink KEY LINK
  ReadRegDWORD $4 HKCU "${REGKEY}" "${KEY}"
  ${If} $4 == 1
    Push "${LINK}"
    Call un.CheckOpenLink
    ${If} $4 == 1
      Delete "${LINK}"
    ${EndIf}
  ${EndIf}
!macroend

Var StageOnly

Section "${PRODUCT} · 必需"
  SectionIn RO
  SetShellVarContext current
  SetRegView 64
  ${If} $StageOnly == 1
    ; Atomically reserve a new folder. Never reuse files, empty folders or junctions.
    StrCpy $INSTDIR "$EXEDIR\payload"
    StrCpy $1 "$INSTDIR"
    System::Call 'kernel32::CreateDirectoryW(w r1, p 0) i.r0'
    ${If} $0 == 0
      SetErrorLevel 3
      Quit
    ${EndIf}
  ${Else}
    ReadRegStr $0 HKCU "${REGKEY}" "InstallLocation"
    ${If} $0 != ""
      ${If} $0 != $INSTDIR
        MessageBox MB_OK|MB_ICONSTOP "请先卸载已安装的${PRODUCT}，或选择原安装目录。" /SD IDOK
        SetErrorLevel 2
        Abort
      ${EndIf}
    ${ElseIf} ${FileExists} "$INSTDIR\HaidoOpen.exe"
    ${OrIf} ${FileExists} "$INSTDIR\Uninstall.exe"
    ${OrIf} ${FileExists} "$INSTDIR\_internal\*.*"
      MessageBox MB_OK|MB_ICONSTOP "此位置已有同名文件或运行库，请选择空目录。" /SD IDOK
      SetErrorLevel 2
      Abort
    ${EndIf}
  ${EndIf}
  ClearErrors
  !insertmacro InstallPayload
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  ${If} ${Errors}
    SetErrorLevel 4
    Quit
  ${EndIf}
  ${If} $StageOnly == 1
    SetErrorLevel 0
    Quit
  ${EndIf}
  !insertmacro MigrateOpenLink "MenuShortcut" "$SMPROGRAMS\${OLD_LINK}" "${MENU_LINK}"
  !insertmacro MigrateOpenLink "DesktopShortcut" "$DESKTOP\${OLD_LINK}" "${DESKTOP_LINK}"
  WriteRegStr HKCU "${REGKEY}" "DisplayName" "${PRODUCT}"
  WriteRegStr HKCU "${REGKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${REGKEY}" "Publisher" "ChenWeiyao"
  WriteRegStr HKCU "${REGKEY}" "DisplayIcon" "$INSTDIR\HaidoOpen.exe"
  WriteRegStr HKCU "${REGKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${REGKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${REGKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${REGKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${REGKEY}" "NoRepair" 1
  WriteRegDWORD HKCU "${REGKEY}" "EstimatedSize" ${PAYLOAD_KB}
SectionEnd

Section "创建开始菜单快捷方式" SEC_MENU
  CreateDirectory "$SMPROGRAMS\${PRODUCT}"
  !insertmacro CreateOpenLink "MenuShortcut" "${MENU_LINK}"
SectionEnd

Section "创建桌面快捷方式" SEC_DESKTOP
  ; 不接管用户已有的“海斗”快捷方式，避免重复创建。
  Push "$DESKTOP\海斗.lnk"
  Call CheckOpenLink
  ${If} $4 != 1
    !insertmacro CreateOpenLink "DesktopShortcut" "${DESKTOP_LINK}"
  ${EndIf}
SectionEnd

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "${PRODUCT}需要 64 位 Windows。" /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  ${GetParameters} $0
  ; Reject malformed stage invocations before they can fall through to installation.
  System::Call 'kernel32::GetCommandLineW() p.r1'
  System::Call 'shlwapi::StrStrIW(p r1, w "/STAGE") p.r1'
  ${If} $1 P<> 0
    ${IfNot} ${Silent}
      SetErrorLevel 2
      Quit
    ${EndIf}
    ${If} $0 != "/S /STAGE"
    ${AndIf} $0 != "/STAGE /S"
      SetErrorLevel 2
      Quit
    ${EndIf}
    StrCpy $StageOnly 1
    Return
  ${EndIf}
  ${GetOptions} $0 "/NODESKTOP" $1
  ${IfNot} ${Errors}
    !insertmacro UnselectSection ${SEC_DESKTOP}
  ${EndIf}
  ${GetOptions} $0 "/NOSTARTMENU" $1
  ${IfNot} ${Errors}
    !insertmacro UnselectSection ${SEC_MENU}
  ${EndIf}
FunctionEnd

Section "Uninstall"
  SetShellVarContext current
  SetRegView 64
  ReadRegStr $0 HKCU "${REGKEY}" "InstallLocation"
  ${If} $0 != $INSTDIR
    MessageBox MB_OK|MB_ICONSTOP "此目录与登记的安装位置不一致，已停止卸载。" /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  Delete "$INSTDIR\HaidoOpen.exe"
  ${If} ${FileExists} "$INSTDIR\HaidoOpen.exe"
    MessageBox MB_OK|MB_ICONSTOP "请先在系统托盘中退出${PRODUCT}，再重新卸载。" /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  !insertmacro RemoveRuntime
  !insertmacro RemoveOpenLink "OpenMenuShortcut" "${MENU_LINK}"
  ${If} $4 == 1
    RMDir "$SMPROGRAMS\${PRODUCT}"
  ${EndIf}
  !insertmacro RemoveOpenLink "OpenDesktopShortcut" "${DESKTOP_LINK}"
  !insertmacro RemoveOpenLink "MenuShortcut" "$SMPROGRAMS\${OLD_LINK}"
  !insertmacro RemoveOpenLink "DesktopShortcut" "$DESKTOP\${OLD_LINK}"
  ReadRegStr $2 HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "HaidoAssistantOpen"
  ${If} $2 == '"$INSTDIR\HaidoOpen.exe" --autostart'
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "HaidoAssistantOpen"
  ${EndIf}
  DeleteRegKey HKCU "${REGKEY}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
