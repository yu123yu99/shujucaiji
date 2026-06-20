from pathlib import Path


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


def test_windows_desktop_launcher_supports_user_selected_postgresql_mode():
    source = _read("packaging/windows/tools/Start-Shujucaiji.ps1")

    assert "Start-PostgreSqlMode" in source
    assert "Start-SqliteMode" in source
    assert "DATABASE_PASSWORD" in source
    assert ".env" in source
    assert "Professional mode requires" in source


def test_windows_desktop_runtime_bootstrap_installs_python_dependencies_without_user_configuration():
    source = _read("packaging/windows/tools/Install-ShujucaijiRuntime.ps1")

    assert ".venv" in source
    assert "requirements.txt" in source
    assert "pip install" in source
    assert "python-$pythonVersion-amd64.exe" in source
    assert "https://www.python.org/ftp/python/" in source
    assert "Invoke-WebRequest" in source
    assert "SHUJICAIJI_PIP_INDEX_URL" in source


def test_windows_installer_script_creates_app_shortcuts_and_keeps_user_data_outside_app_dir():
    source = _read("packaging/windows/installer.nsi")

    assert "RequestExecutionLevel user" in source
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


def test_windows_installer_entrypoint_uses_powershell_launcher():
    source = _read("packaging/windows/StartShujucaiji.cmd")

    assert "Start-Shujucaiji.ps1" in source
    assert "ExecutionPolicy Bypass" in source
    assert "%~dp0" in source
