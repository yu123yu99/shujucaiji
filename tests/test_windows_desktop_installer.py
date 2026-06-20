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

    assert "BundleOfflineRuntime" in source
    assert ".runtime\\python" in source
    assert "Copy-OfflinePythonRuntime" in source
    assert "Test-OfflinePythonRuntime" in source
    assert "Write-ApplicationIcon" in source
    assert "app.ico" in source
    assert "Invoke-WebRequest" not in source
    assert "pip install" not in source


def test_windows_installer_entrypoint_uses_powershell_launcher():
    source = _read("packaging/windows/StartShujucaiji.cmd")

    assert "Shujucaiji-Tray.ps1" in source
    assert "ExecutionPolicy Bypass" in source
    assert "%~dp0" in source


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
