from pathlib import Path
import subprocess


INSTALLER_ROOT = Path("packaging/windows")


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def test_windows_desktop_launcher_defaults_to_self_contained_sqlite_runtime():
    source = _read("packaging/windows/tools/Start-Shujucaiji.ps1")

    assert "runtime.mode" in source
    assert "sqlite" in source
    assert "postgresql" in source
    assert "DATABASE_DB_TYPE" in source
    assert "sqlite" in source
    assert "DATABASE_SQLITE_PATH" in source
    assert "ShujucaijiPlatformData" in source
    assert "API_KEYS_PATH" in source
    assert "SERVER_STATIC_DIR" in source
    assert "frontend\\dist" in source
    assert "redis-server" not in source.lower()
    assert "npm run dev" not in source.lower()
    assert "Invoke-WebRequest" not in source
    assert "pip install" not in source


def test_windows_desktop_launcher_supports_user_selected_postgresql_mode():
    source = _read("packaging/windows/tools/Start-Shujucaiji.ps1")

    assert "Start-PostgreSqlMode" in source
    assert "Start-SqliteMode" in source
    assert "DATABASE_PASSWORD" in source
    assert ".env" in source
    assert "Professional mode requires" in source


def test_windows_desktop_launcher_uses_bundled_python_runtime_without_first_launch_network():
    source = _read("packaging/windows/tools/Install-ShujucaijiRuntime.ps1")
    launcher = _read("packaging/windows/tools/Start-Shujucaiji.ps1")

    assert ".runtime\\python\\python.exe" in source
    assert "bundled Python runtime" in source
    assert "Invoke-WebRequest" not in source
    assert "pip install" not in source
    assert "python.org" not in source.lower()
    assert "| Out-Host" in launcher
    assert "SHUJICAIJI_DENO_PATH" in launcher
    assert r".runtime\deno\deno.exe" in launcher


def test_windows_desktop_includes_tray_start_stop_controller():
    source = _read("packaging/windows/tools/Shujucaiji-Tray.ps1")

    assert "System.Windows.Forms.NotifyIcon" in source
    assert "ContextMenuStrip" in source
    assert "Start Platform" in source
    assert "Stop Platform" in source
    assert "Open Platform" in source
    assert "server.pid" in source
    assert "Stop-ShujucaijiServer" in source


def test_windows_uninstaller_stops_running_server_and_tray_before_removal():
    process_control = _read("packaging/windows/tools/Shujucaiji-ProcessControl.ps1")
    stop_script = _read("packaging/windows/tools/Stop-Shujucaiji.ps1")
    installer = _read("packaging/windows/installer.nsi")

    assert "server.pid" in process_control
    assert "tray.pid" in process_control
    assert "Stop-Process" in process_control
    assert "Stop-ShujucaijiServer" in process_control
    assert "Stop-ShujucaijiTray" in process_control
    assert "IncludeTray" in stop_script
    assert "Stop-Shujucaiji.ps1" in installer
    assert installer.index("Stop-Shujucaiji.ps1") < installer.index('RMDir /r "$INSTDIR"')


def test_windows_installer_registers_standard_windows_uninstall_entry():
    installer = _read("packaging/windows/installer.nsi")
    uninstall = _read("packaging/windows/uninstall_experience.nsh")

    assert "RegisterApplicationUninstaller" in installer
    assert "UnregisterApplicationUninstaller" in installer
    assert "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall" in uninstall
    assert '"DisplayName"' in uninstall
    assert '"DisplayVersion"' in uninstall
    assert '"Publisher"' in uninstall
    assert '"InstallLocation"' in uninstall
    assert '"DisplayIcon"' in uninstall
    assert '"UninstallString"' in uninstall
    assert '"QuietUninstallString"' in uninstall
    assert '"NoModify"' in uninstall
    assert '"NoRepair"' in uninstall
    assert '"EstimatedSize"' in uninstall


def test_windows_uninstaller_detects_database_mode_and_preserves_data_by_default():
    installer = _read("packaging/windows/installer.nsi")
    uninstall = _read("packaging/windows/uninstall_experience.nsh")

    assert "UninstPage custom un.UninstallDataPageCreate un.UninstallDataPageLeave" in installer
    assert "Function un.onInit" in uninstall
    assert "$INSTDIR\\runtime.mode" in uninstall
    assert "UninstallRuntimeMode" in uninstall
    assert "UninstallRemoveUserData" in uninstall
    assert 'StrCpy $UninstallRemoveUserData "0"' in uninstall
    assert "保留用户数据" in uninstall
    assert "彻底删除本地数据" in uninstall
    assert "NSD_CreateRadioButton" in uninstall
    assert "NSD_Check" in uninstall


def test_windows_uninstaller_warns_by_mode_and_never_deletes_external_databases():
    installer = _read("packaging/windows/installer.nsi")
    uninstall = _read("packaging/windows/uninstall_experience.nsh")

    assert "SQLite 数据库" in uninstall
    assert "MB_ICONEXCLAMATION|MB_YESNO" in uninstall
    assert "PostgreSQL/Redis 数据不会被自动删除" in uninstall
    assert "pgAdmin" in uninstall
    assert "dropdb" in uninstall
    assert "redis-cli" in uninstall
    assert "!ifndef USER_DATA_ROOT" in installer
    assert '!define USER_DATA_ROOT "$LOCALAPPDATA\\ShujucaijiPlatformData"' in installer
    assert 'RMDir /r "${USER_DATA_ROOT}"' in installer
    assert "UninstallRemoveUserData" in installer
    assert "nsExec::ExecToLog 'dropdb" not in uninstall
    assert "nsExec::ExecToLog 'redis-cli" not in uninstall
    assert "DROP DATABASE" not in uninstall
    assert "FLUSHALL" not in uninstall


def test_windows_installer_script_creates_app_shortcuts_and_keeps_user_data_outside_app_dir():
    source = _read("packaging/windows/installer.nsi")

    assert "RequestExecutionLevel user" in source
    assert "Icon " in source
    assert "UninstallIcon " in source
    assert "RuntimeModePageCreate" in source
    assert "RuntimeModePageLeave" in source
    assert "nsDialogs::Create" in source
    assert "NSD_CreateRadioButton" in source
    assert "SQLite" in source
    assert "PostgreSQL/Redis" in source
    assert "runtime.mode" in source
    assert "$LOCALAPPDATA\\ShujucaijiPlatform" in source
    assert "CreateShortCut \"$DESKTOP\\数据采集平台.lnk\"" in source
    assert "CreateShortCut \"$SMPROGRAMS\\数据采集平台\\数据采集平台.lnk\"" in source
    assert "$INSTDIR\\assets\\app.ico" in source
    assert "ShujucaijiPlatformData" in source
    assert "RMDir /r \"$INSTDIR\"" in source
    assert "060122" not in source
    assert "DATABASE_PASSWORD" not in source


def test_windows_installer_build_script_stages_static_frontend_without_node_runtime_requirement():
    source = _read("packaging/windows/build_installer.ps1")

    assert "npm run build" in source
    assert "frontend\\dist" in source
    assert "node_modules" in source
    assert "tests" in source
    assert "makensis" in source.lower()
    assert "Shujucaiji_Setup" in source
    assert "POSTGRES_PASSWORD" not in source


def test_windows_installer_build_script_bundles_offline_runtime_and_icon():
    source = _read("packaging/windows/build_installer.ps1")
    icon_path = INSTALLER_ROOT / "assets" / "app.ico"

    assert "BundleOfflineRuntime" in source
    assert ".runtime\\python" in source
    assert "Copy-OfflinePythonRuntime" in source
    assert "Test-OfflinePythonRuntime" in source
    assert "IconSource" in source
    assert "SHUJICAIJI_ICON_SOURCE" in source
    assert "Resolve-ApplicationIconSource" in source
    assert "Write-ApplicationIcon" in source
    assert "Copy-Item -LiteralPath $SourcePath" in source
    assert "app.ico" in source
    assert icon_path.is_file()
    assert icon_path.stat().st_size > 0
    assert "Invoke-WebRequest" not in source
    assert "pip install" not in source


def test_windows_installer_bundles_pinned_media_resolver_runtime_with_hash_manifest():
    requirements = _read("requirements.txt")
    build_script = _read("packaging/windows/build_installer.ps1")
    installer = _read("packaging/windows/installer.nsi")
    notices = _read("THIRD_PARTY_NOTICES.md")

    assert "yt-dlp[default,curl-cffi]==2026.6.9" in requirements
    assert "yt-dlp-ejs==0.8.0" in requirements
    assert "imageio-ffmpeg==0.6.0" in requirements
    assert '$fallbackVersion = "1.1.0"' in build_script
    assert '!define APP_VERSION "1.1.0"' in installer
    assert "DenoSource" in build_script
    assert "2.8.3" in build_script
    assert ".runtime\\deno\\deno.exe" in build_script
    assert "Get-FileHash" in build_script
    assert "runtime-manifest.json" in build_script
    assert "yt_dlp" in build_script
    assert "yt_dlp_ejs" in build_script
    assert "imageio_ffmpeg" in build_script
    assert "Deno" in notices
    assert "FFmpeg" in notices
    assert "source" in notices.lower() or "源码" in notices


def test_windows_installer_build_script_calculates_installed_size_for_windows_apps():
    source = _read("packaging/windows/build_installer.ps1")

    assert "Get-StagingSizeKilobytes" in source
    assert "ESTIMATED_SIZE_KB" in source
    assert "/DESTIMATED_SIZE_KB=" in source


def test_windows_installer_entrypoint_uses_powershell_launcher():
    source = _read("packaging/windows/StartShujucaiji.cmd")

    assert "Shujucaiji-Tray.ps1" in source
    assert "ExecutionPolicy Bypass" in source
    assert "%~dp0" in source


def test_windows_launcher_reports_the_bundled_python_as_runtime_environment():
    source = _read("packaging/windows/tools/Start-Shujucaiji.ps1")

    runtime_key = '"RUNTIME_ENVIRONMENT_PYTHON_EXECUTABLE_PATH"'
    assert runtime_key in source
    assert '$python,' in source[source.index(runtime_key):]
    assert source.index(runtime_key) < source.index(
        '$serverProcess = Start-Process'
    )


def test_windows_installer_powershell_scripts_parse_in_windows_powershell():
    scripts = sorted(INSTALLER_ROOT.rglob("*.ps1"))

    for script in scripts:
        command = (
            "$tokens=$null; $errors=$null; "
            f"[System.Management.Automation.Language.Parser]::ParseFile('{script.resolve()}', "
            "[ref]$tokens, [ref]$errors) | Out-Null; "
            "if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Error $_.Message }; exit 1 }"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

        assert result.returncode == 0, f"{script}: {result.stderr}"
