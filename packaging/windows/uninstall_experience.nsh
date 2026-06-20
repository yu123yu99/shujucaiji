!define SHUJICAIJI_UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\ShujucaijiPlatform"

Var UninstallRuntimeMode
Var UninstallRemoveUserData
Var UninstallKeepDataRadio
Var UninstallDeleteDataRadio

!macro RegisterApplicationUninstaller
    WriteRegStr HKCU "${SHUJICAIJI_UNINSTALL_KEY}" "DisplayName" "数据采集平台"
    WriteRegStr HKCU "${SHUJICAIJI_UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
    WriteRegStr HKCU "${SHUJICAIJI_UNINSTALL_KEY}" "Publisher" "Shujucaiji"
    WriteRegStr HKCU "${SHUJICAIJI_UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${SHUJICAIJI_UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\assets\app.ico"
    WriteRegStr HKCU "${SHUJICAIJI_UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegStr HKCU "${SHUJICAIJI_UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
    WriteRegDWORD HKCU "${SHUJICAIJI_UNINSTALL_KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${SHUJICAIJI_UNINSTALL_KEY}" "NoRepair" 1
    WriteRegDWORD HKCU "${SHUJICAIJI_UNINSTALL_KEY}" "EstimatedSize" ${ESTIMATED_SIZE_KB}
!macroend

!macro UnregisterApplicationUninstaller
    DeleteRegKey HKCU "${SHUJICAIJI_UNINSTALL_KEY}"
!macroend

Function un.onInit
    StrCpy $UninstallRuntimeMode "sqlite"
    StrCpy $UninstallRemoveUserData "0"

    IfFileExists "$INSTDIR\runtime.mode" 0 uninstall_mode_done
    ClearErrors
    FileOpen $0 "$INSTDIR\runtime.mode" r
    IfErrors uninstall_mode_done
    FileRead $0 $1
    FileClose $0
    StrCpy $1 $1 10
    StrCmp $1 "postgresql" 0 uninstall_mode_done
    StrCpy $UninstallRuntimeMode "postgresql"

uninstall_mode_done:
FunctionEnd

Function un.UninstallDataPageCreate
    nsDialogs::Create 1018
    Pop $0
    ${If} $0 == error
        Abort
    ${EndIf}

    ${NSD_CreateLabel} 0 0 100% 18u "请选择用户数据处理方式："
    Pop $0

    ${If} $UninstallRuntimeMode == "postgresql"
        ${NSD_CreateLabel} 0 22u 100% 18u "当前模式：PostgreSQL/Redis 专业模式"
    ${Else}
        ${NSD_CreateLabel} 0 22u 100% 18u "当前模式：SQLite 单机模式"
    ${EndIf}
    Pop $0

    ${NSD_CreateRadioButton} 0 50u 100% 26u "保留用户数据（推荐，可重新安装后继续使用）"
    Pop $UninstallKeepDataRadio
    ${NSD_Check} $UninstallKeepDataRadio

    ${NSD_CreateRadioButton} 0 82u 100% 26u "彻底删除本地数据"
    Pop $UninstallDeleteDataRadio

    ${If} $UninstallRuntimeMode == "postgresql"
        ${NSD_CreateLabel} 0 116u 100% 58u "只会删除本机配置、缓存、日志和导出文件。外部 PostgreSQL/Redis 数据不会被自动删除；卸载前请确认已完成必要备份。"
    ${Else}
        ${NSD_CreateLabel} 0 116u 100% 58u "彻底删除会清除本机 SQLite 数据库、标注数据、导出文件、日志和配置，删除后无法恢复。"
    ${EndIf}
    Pop $0

    nsDialogs::Show
FunctionEnd

Function un.UninstallDataPageLeave
    ${NSD_GetState} $UninstallDeleteDataRadio $0
    ${If} $0 == ${BST_CHECKED}
        StrCpy $UninstallRemoveUserData "1"
        ${If} $UninstallRuntimeMode == "sqlite"
            MessageBox MB_ICONEXCLAMATION|MB_YESNO "即将永久删除 SQLite 数据库以及全部本地数据。此操作无法撤销，是否继续？" IDYES sqlite_delete_confirmed
            Abort
sqlite_delete_confirmed:
        ${Else}
            MessageBox MB_ICONINFORMATION|MB_OK "本次卸载只删除本地数据，不会删除外部 PostgreSQL/Redis 数据。若确实需要删除外部数据，请先备份，然后使用 pgAdmin 或 dropdb -h <主机> -U <用户> <数据库名> 删除 PostgreSQL 数据库；使用 redis-cli -n <数据库编号> FLUSHDB 清理对应 Redis 逻辑库。请勿对共享 Redis 误用全库清理命令。"
        ${EndIf}
    ${Else}
        StrCpy $UninstallRemoveUserData "0"
    ${EndIf}
FunctionEnd
