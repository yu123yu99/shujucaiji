Unicode True
RequestExecutionLevel user

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "nsDialogs.nsh"

!ifndef APP_VERSION
!define APP_VERSION "1.0.2"
!endif

!ifndef STAGING_DIR
!define STAGING_DIR "..\..\build\windows-installer\staging"
!endif

!ifndef OUTPUT_DIR
!define OUTPUT_DIR "..\..\dist"
!endif

Name "数据采集平台"
OutFile "${OUTPUT_DIR}\Shujucaiji_Setup_${APP_VERSION}.exe"
InstallDir "$LOCALAPPDATA\ShujucaijiPlatform"
InstallDirRegKey HKCU "Software\ShujucaijiPlatform" "InstallDir"
BrandingText "数据采集平台 ${APP_VERSION}"

Var RuntimeMode
Var SQLiteRadio
Var PostgresRadio

!insertmacro MUI_PAGE_WELCOME
Page custom RuntimeModePageCreate RuntimeModePageLeave
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\StartShujucaiji.cmd"
!define MUI_FINISHPAGE_RUN_TEXT "立即启动数据采集平台"
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
    StrCpy $RuntimeMode "sqlite"
FunctionEnd

Function RuntimeModePageCreate
    nsDialogs::Create 1018
    Pop $0
    ${If} $0 == error
        Abort
    ${EndIf}

    ${NSD_CreateLabel} 0 0 100% 24u "请选择安装后的运行模式："
    Pop $0

    ${NSD_CreateRadioButton} 0 34u 100% 32u "单机版 SQLite（推荐）：无需配置数据库，适合个人电脑和普通用户。"
    Pop $SQLiteRadio
    ${NSD_Check} $SQLiteRadio

    ${NSD_CreateRadioButton} 0 72u 100% 32u "PostgreSQL/Redis 专业模式：适合多人协作或已有数据库环境的高级用户。"
    Pop $PostgresRadio

    ${NSD_CreateLabel} 0 116u 100% 40u "说明：专业模式不会把数据库密码写进安装包；首次启动时会读取用户本机 .env。"
    Pop $0

    nsDialogs::Show
FunctionEnd

Function RuntimeModePageLeave
    ${NSD_GetState} $PostgresRadio $0
    ${If} $0 == ${BST_CHECKED}
        StrCpy $RuntimeMode "postgresql"
    ${Else}
        StrCpy $RuntimeMode "sqlite"
    ${EndIf}
FunctionEnd

Section "Install"
    SetOutPath "$INSTDIR"
    File /r "${STAGING_DIR}\*.*"

    FileOpen $0 "$INSTDIR\runtime.mode" w
    FileWrite $0 "$RuntimeMode$\r$\n"
    FileClose $0

    CreateDirectory "$LOCALAPPDATA\ShujucaijiPlatformData"
    CreateDirectory "$SMPROGRAMS\数据采集平台"
    CreateShortCut "$DESKTOP\数据采集平台.lnk" "$INSTDIR\StartShujucaiji.cmd" "" "$INSTDIR\StartShujucaiji.cmd"
    CreateShortCut "$SMPROGRAMS\数据采集平台\数据采集平台.lnk" "$INSTDIR\StartShujucaiji.cmd" "" "$INSTDIR\StartShujucaiji.cmd"
    CreateShortCut "$SMPROGRAMS\数据采集平台\卸载数据采集平台.lnk" "$INSTDIR\Uninstall.exe"

    WriteRegStr HKCU "Software\ShujucaijiPlatform" "InstallDir" "$INSTDIR"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
SectionEnd

Section "Uninstall"
    Delete "$DESKTOP\数据采集平台.lnk"
    Delete "$SMPROGRAMS\数据采集平台\数据采集平台.lnk"
    Delete "$SMPROGRAMS\数据采集平台\卸载数据采集平台.lnk"
    RMDir "$SMPROGRAMS\数据采集平台"
    DeleteRegKey HKCU "Software\ShujucaijiPlatform"
    RMDir /r "$INSTDIR"
SectionEnd
