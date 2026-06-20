from pathlib import Path

from fastapi.middleware.cors import CORSMiddleware

from main import create_app


def _active_dockerignore_lines() -> set[str]:
    return {
        line.strip()
        for line in Path(".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }


def test_dockerfile_builds_frontend_assets_inside_image():
    source = Path("Dockerfile").read_text(encoding="utf-8")

    assert "FROM node:" in source
    assert "npm run build" in source
    assert "COPY --from=frontend-builder" in source
    assert "rm -rf" in source
    assert "frontend/src" in source


def test_dockerfile_has_nginx_web_target_with_built_frontend_assets():
    source = Path("Dockerfile").read_text(encoding="utf-8")

    assert "FROM nginx:alpine AS web" in source
    assert "COPY nginx.conf /etc/nginx/nginx.conf" in source
    assert "COPY --from=frontend-builder /frontend/dist /usr/share/nginx/html" in source


def test_compose_web_service_uses_image_built_frontend_assets():
    source = Path("docker-compose.yml").read_text(encoding="utf-8")
    web_section = source.split("  web:", 1)[1]

    assert "target: web" in web_section
    assert "./frontend/dist:/usr/share/nginx/html" not in web_section
    assert "./nginx.conf:/etc/nginx/nginx.conf" not in web_section


def test_compose_worker_uses_runtime_queue_module():
    source = Path("docker-compose.yml").read_text(encoding="utf-8")
    worker_section = source.split("  celery_worker:", 1)[1].split("  web:", 1)[0]

    assert "-A src.runtime.celery_app" in worker_section
    assert "src.trainer" not in worker_section


def test_windows_launcher_uses_runtime_queue_module():
    source = Path("run_platform.bat").read_text(encoding="utf-8")

    assert "-A src.runtime.celery_app" in source
    assert "src.trainer.celery_app" not in source


def test_compose_runs_schema_migrations_before_application_services():
    source = Path("docker-compose.yml").read_text(encoding="utf-8")
    migrate_section = source.split("  migrate:", 1)[1].split("  app:", 1)[0]
    app_section = source.split("  app:", 1)[1].split("  celery_worker:", 1)[0]
    worker_section = source.split("  celery_worker:", 1)[1].split("  web:", 1)[0]

    assert "python -m alembic upgrade head" in migrate_section
    assert "migrate:" in app_section
    assert "condition: service_completed_successfully" in app_section
    assert "migrate:" in worker_section
    assert "condition: service_completed_successfully" in worker_section


def test_ci_runs_backend_frontend_and_postgres_integration_gates():
    source = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")

    assert "backend-windows:" in source
    assert "postgres-integration:" in source
    assert "frontend:" in source
    assert "actions/setup-node@v4" in source
    assert "npm ci" in source
    assert "npm test" in source
    assert "npm run lint" in source
    assert "npm run build" in source
    assert "postgres:" in source
    assert "redis:" in source
    assert "DATABASE_DB_TYPE: postgresql" in source
    assert "python -m alembic upgrade head" in source
    assert "python -m pytest tests/test_postgres_integration.py" in source


def test_dockerignore_keeps_frontend_sources_needed_by_build_stage():
    ignored = _active_dockerignore_lines()

    assert "frontend/node_modules/" in ignored
    assert "frontend/src/" not in ignored
    assert "frontend/public/" not in ignored
    assert "frontend/package.json" not in ignored
    assert "frontend/package-lock.json" not in ignored
    assert "frontend/vite.config.js" not in ignored


def test_windows_launcher_bridges_postgres_password_env_names():
    source = Path("run_platform.bat").read_text(encoding="utf-8")

    assert 'if "%DATABASE_PASSWORD%"=="" if not "%POSTGRES_PASSWORD%"=="" set "DATABASE_PASSWORD=%POSTGRES_PASSWORD%"' in source
    assert 'if "%POSTGRES_PASSWORD%"=="" if not "%DATABASE_PASSWORD%"=="" set "POSTGRES_PASSWORD=%DATABASE_PASSWORD%"' in source


def test_windows_launcher_prompts_for_missing_postgres_password_without_persisting_secret():
    source = Path("run_platform.bat").read_text(encoding="utf-8")

    assert "Read-Host 'Enter PostgreSQL password' -AsSecureString" in source
    assert "DATABASE_PASSWORD is required" in source
    password_assignments = [
        line.strip()
        for line in source.splitlines()
        if line.strip().lower().startswith('set "database_password=')
    ]
    assert all("%" in line for line in password_assignments)
    assert "config.yaml" not in source.lower().split("Read-Host 'Enter PostgreSQL password' -AsSecureString", 1)[-1]


def test_windows_launcher_validates_postgres_and_runtime_health():
    source = Path("run_platform.bat").read_text(encoding="utf-8")

    assert "PGPASSWORD=%DATABASE_PASSWORD%" in source
    assert "%POSTGRES_HOME%\\bin\\psql.exe" in source
    assert "/api/config/system-status" in source
    assert "celery_active" in source
    assert "redis_connected" in source


def test_windows_launcher_starts_services_before_opening_frontend():
    source = Path("run_platform.bat").read_text(encoding="utf-8")

    assert 'start "COLLECTIVE.AI API Server" cmd /k ""%PYTHON_EXE%" main.py"' in source
    assert "call :wait_for_api" in source
    assert "call :check_async_health" in source
    assert 'start "" "%FRONTEND_URL%"' in source


def test_windows_launcher_avoids_duplicate_celery_workers():
    source = Path("run_platform.bat").read_text(encoding="utf-8")

    assert "Get-CimInstance Win32_Process" in source
    assert "$_.Name -like 'python*'" in source
    assert "$_.CommandLine -match '-m celery'" in source
    assert "Celery worker process already detected" in source


def test_windows_launcher_supports_noninteractive_verification_mode():
    source = Path("run_platform.bat").read_text(encoding="utf-8")

    assert "LAUNCHER_NO_PAUSE" in source
    assert "LAUNCHER_SKIP_OPEN" in source


def test_windows_launcher_loads_portable_environment_file_from_project_root():
    source = Path("run_platform.bat").read_text(encoding="utf-8")

    assert 'cd /d "%~dp0"' in source
    assert 'if "%PLATFORM_ENV_FILE%"=="" set "PLATFORM_ENV_FILE=%CD%\\.env"' in source
    assert "call :load_environment_file" in source
    assert 'for /f "usebackq eol=# tokens=1,* delims=="' in source


def test_windows_launcher_bridges_runtime_preflight_paths():
    source = Path("run_platform.bat").read_text(encoding="utf-8")

    assert 'RUNTIME_ENVIRONMENT_PYTHON_EXECUTABLE_PATH=%PYTHON_EXE%' in source
    assert 'RUNTIME_ENVIRONMENT_POSTGRESQL_INSTALL_DIR=%POSTGRES_HOME%' in source


def test_portable_environment_template_covers_native_and_compose_runtime():
    source = Path(".env.example").read_text(encoding="utf-8")

    for key in (
        "PYTHON_EXE",
        "POSTGRES_HOME",
        "DATABASE_HOST",
        "DATABASE_PORT",
        "DATABASE_USER",
        "DATABASE_PASSWORD",
        "DATABASE_NAME",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "POSTGRES_DB",
        "REDIS_URL",
        "SERVER_PORT",
        "FRONTEND_PORT",
    ):
        assert f"{key}=" in source

    assert "060122" not in source


def test_frontend_api_timeout_is_runtime_configured():
    runtime_source = Path("frontend/src/config/runtime.js").read_text(encoding="utf-8")
    api_source = Path("frontend/src/services/api.js").read_text(encoding="utf-8")

    assert "VITE_API_BASE_URL" in runtime_source
    assert "VITE_API_REQUEST_TIMEOUT_MS" in runtime_source
    assert "fetchWithTimeout" in api_source
    assert "getSystemStatus()" in api_source
    assert "getImages()" in api_source


def test_vite_proxy_target_and_errors_are_runtime_configured():
    source = Path("frontend/vite.config.js").read_text(encoding="utf-8")

    assert "loadEnv" in source
    assert "VITE_API_PROXY_TARGET" in source
    assert "ws: true" in source
    assert "proxy.on('error'" in source
    assert "API proxy target is unavailable" in source


def test_runtime_dependencies_include_websocket_protocol_support():
    requirements = Path("requirements.txt").read_text(encoding="utf-8")
    assert "websockets>=" in requirements


def test_wildcard_cors_origin_disables_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("API_KEYS_PATH", raising=False)
    local_keys_path = tmp_path / "api_keys.yaml"
    config_path = tmp_path / "cors_config.yaml"
    static_dir = tmp_path / "missing_frontend"
    model_dir = tmp_path / "models"
    config_path.write_text(
        "\n".join(
            [
                "secrets:",
                f"  api_keys_path: {local_keys_path.as_posix()}",
                "server:",
                "  allow_origins:",
                '    - "*"',
                "  openapi:",
                "    title: Test API",
                "    description: Test training preparation API",
                "    version: 1.0.0",
                f"  static_dir: {static_dir.as_posix()}",
                "storage:",
                f"  model_dir: {model_dir.as_posix()}",
            ]
        ),
        encoding="utf-8",
    )

    app = create_app(str(config_path))

    cors_middleware = next(
        middleware
        for middleware in app.user_middleware
        if middleware.cls is CORSMiddleware
    )
    assert cors_middleware.kwargs["allow_credentials"] is False


def test_worker_sse_does_not_synthesize_telemetry_with_random_values():
    source = Path("src/api/routes/config.py").read_text(encoding="utf-8")
    sse_section = source.split('router.get("/celery/workers/sse")', 1)[1]
    sse_section = sse_section.split('router.post("/celery/workers/cleanup")', 1)[0]

    assert "random.uniform" not in sse_section
