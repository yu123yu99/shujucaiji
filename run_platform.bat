@echo off
setlocal EnableExtensions
cd /d "%~dp0"
rem COLLECTIVE.AI Platform Launcher
rem Avoid using double colon (::) inside parentheses as it causes fatal syntax errors in CMD.

title COLLECTIVE.AI Platform Launcher
color 0B

echo ==========================================================
echo           COLLECTIVE.AI PLATFORM ENGINE LAUNCHER
echo ==========================================================

if "%PLATFORM_ENV_FILE%"=="" set "PLATFORM_ENV_FILE=%CD%\.env"
call :load_environment_file

if "%PYTHON_EXE%"=="" set "PYTHON_EXE=D:\Anaconda3\envs\shujucaiji\python.exe"
if "%POSTGRES_HOME%"=="" set "POSTGRES_HOME=D:\PostgreSQL"
if "%PGDATA%"=="" set "PGDATA=%POSTGRES_HOME%\data"
if "%DATABASE_HOST%"=="" set "DATABASE_HOST=127.0.0.1"
if "%DATABASE_PORT%"=="" set "DATABASE_PORT=5432"
if "%DATABASE_USER%"=="" set "DATABASE_USER=postgres"
if "%DATABASE_NAME%"=="" set "DATABASE_NAME=shujucaiji"
if "%REDIS_URL%"=="" set "REDIS_URL=redis://127.0.0.1:6379/0"
if "%REDIS_PORT%"=="" set "REDIS_PORT=6379"
if "%SERVER_PORT%"=="" set "SERVER_PORT=8000"
if "%SERVER_URL%"=="" set "SERVER_URL=http://127.0.0.1:%SERVER_PORT%"
if "%FRONTEND_PORT%"=="" set "FRONTEND_PORT=5173"
if "%FRONTEND_URL%"=="" set "FRONTEND_URL=http://127.0.0.1:%FRONTEND_PORT%/"
if "%FRONTEND_DIR%"=="" set "FRONTEND_DIR=%CD%\frontend"
if "%SERVER_STARTUP_TIMEOUT_SECONDS%"=="" set "SERVER_STARTUP_TIMEOUT_SECONDS=60"
if "%ASYNC_HEALTH_TIMEOUT_SECONDS%"=="" set "ASYNC_HEALTH_TIMEOUT_SECONDS=45"
if "%RUNTIME_ENVIRONMENT_PYTHON_EXECUTABLE_PATH%"=="" set "RUNTIME_ENVIRONMENT_PYTHON_EXECUTABLE_PATH=%PYTHON_EXE%"
if "%RUNTIME_ENVIRONMENT_POSTGRESQL_INSTALL_DIR%"=="" set "RUNTIME_ENVIRONMENT_POSTGRESQL_INSTALL_DIR=%POSTGRES_HOME%"

call :bridge_password_env
call :ensure_database_password
if errorlevel 1 goto :fatal

echo [*] Phase 1: Checking PostgreSQL...
call :ensure_postgres
if errorlevel 1 goto :fatal
call :validate_postgres_login
if errorlevel 1 goto :fatal

echo [*] Phase 2: Checking Redis and Celery...
call :ensure_redis
call :start_celery_if_redis

echo [*] Phase 3: Launching backend API server...
call :start_backend
call :wait_for_api
if errorlevel 1 goto :fatal

echo [*] Phase 4: Checking async queue health...
call :check_async_health
if errorlevel 1 (
    echo [Warning] Async queue health check did not fully pass. The API is online, but some async jobs may degrade.
)

echo [*] Phase 5: Launching frontend dashboard...
call :start_frontend

echo ==========================================================
echo [OK] Platform startup sequence completed.
echo [Info] Frontend: %FRONTEND_URL%
echo [Info] Backend:  %SERVER_URL%
echo [Info] API health endpoint: %SERVER_URL%/api/config/system-status
echo [Info] Backend, Celery, and frontend run in separate windows when launched by this script.
echo ==========================================================
if not "%LAUNCHER_SKIP_OPEN%"=="1" start "" "%FRONTEND_URL%"
if "%LAUNCHER_NO_PAUSE%"=="1" exit /b 0
pause
exit /b 0

:load_environment_file
if not exist "%PLATFORM_ENV_FILE%" exit /b 0
echo [*] Loading environment configuration from %PLATFORM_ENV_FILE%...
for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%PLATFORM_ENV_FILE%") do (
    if not "%%A"=="" if not defined %%A set "%%A=%%B"
)
exit /b 0

:fatal
echo ==========================================================
echo [ERROR] Platform startup failed. Review the messages above.
echo ==========================================================
if "%LAUNCHER_NO_PAUSE%"=="1" exit /b 1
pause
exit /b 1

:bridge_password_env
if "%DATABASE_PASSWORD%"=="" if not "%POSTGRES_PASSWORD%"=="" set "DATABASE_PASSWORD=%POSTGRES_PASSWORD%"
if "%POSTGRES_PASSWORD%"=="" if not "%DATABASE_PASSWORD%"=="" set "POSTGRES_PASSWORD=%DATABASE_PASSWORD%"
exit /b 0

:ensure_database_password
if not "%DATABASE_PASSWORD%"=="" exit /b 0
echo [Action] DATABASE_PASSWORD is required for PostgreSQL.
echo [Info] The password is read only into this launcher process and is not written to project files.
for /f "usebackq delims=" %%P in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=Read-Host 'Enter PostgreSQL password' -AsSecureString; $b=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($p); try{[Runtime.InteropServices.Marshal]::PtrToStringBSTR($b)} finally{[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b)}"`) do set "DATABASE_PASSWORD=%%P"
if "%DATABASE_PASSWORD%"=="" (
    echo [Error] DATABASE_PASSWORD is required.
    exit /b 1
)
if "%POSTGRES_PASSWORD%"=="" set "POSTGRES_PASSWORD=%DATABASE_PASSWORD%"
exit /b 0

:ensure_postgres
netstat -ano | findstr ":%DATABASE_PORT%" >nul
if %errorlevel% equ 0 (
    echo [OK] PostgreSQL listener detected on port %DATABASE_PORT%.
    exit /b 0
)

if exist "%POSTGRES_HOME%\bin\pg_ctl.exe" (
    echo [PostgreSQL Launcher] PostgreSQL not detected on %DATABASE_PORT%. Starting from %POSTGRES_HOME%...
    "%POSTGRES_HOME%\bin\pg_ctl.exe" start -D "%PGDATA%" -l "%POSTGRES_HOME%\postgresql.log"
    timeout /t 4 /nobreak >nul
) else (
    echo [Error] PostgreSQL is not running and pg_ctl.exe was not found under %POSTGRES_HOME%.
    exit /b 1
)

netstat -ano | findstr ":%DATABASE_PORT%" >nul
if %errorlevel% neq 0 (
    echo [Error] PostgreSQL did not start on port %DATABASE_PORT%.
    exit /b 1
)
echo [OK] PostgreSQL is listening on port %DATABASE_PORT%.
exit /b 0

:validate_postgres_login
if not exist "%POSTGRES_HOME%\bin\psql.exe" (
    echo [Warning] psql.exe not found under %POSTGRES_HOME%. Skipping authentication probe.
    exit /b 0
)

set "PGPASSWORD=%DATABASE_PASSWORD%"
"%POSTGRES_HOME%\bin\psql.exe" -h "%DATABASE_HOST%" -p "%DATABASE_PORT%" -U "%DATABASE_USER%" -d postgres -c "select 1" >nul 2>nul
if errorlevel 1 (
    set "PGPASSWORD="
    echo [Error] PostgreSQL authentication failed for user "%DATABASE_USER%" on %DATABASE_HOST%:%DATABASE_PORT%.
    echo [Info] Re-run this launcher and enter the real PostgreSQL password.
    exit /b 1
)
set "PGPASSWORD="
echo [OK] PostgreSQL authentication probe passed.
exit /b 0

:ensure_redis
netstat -ano | findstr ":%REDIS_PORT%" >nul
if %errorlevel% equ 0 (
    echo [OK] Active Redis instance detected on port %REDIS_PORT%.
    exit /b 0
)

echo [Info] Redis not running on port %REDIS_PORT%. Attempting to auto-start local Redis...

if exist "%ProgramFiles%\Redis\redis-server.exe" (
    echo [Redis Launcher] Found Windows Redis in Program Files. Launching...
    start "COLLECTIVE.AI Redis Service" /min "%ProgramFiles%\Redis\redis-server.exe"
    timeout /t 2 /nobreak >nul
) else if exist "%ProgramFiles(x86)%\Redis\redis-server.exe" (
    echo [Redis Launcher] Found Windows Redis in Program Files (x86). Launching...
    start "COLLECTIVE.AI Redis Service" /min "%ProgramFiles(x86)%\Redis\redis-server.exe"
    timeout /t 2 /nobreak >nul
) else (
    where wsl >nul 2>nul
    if %errorlevel% equ 0 (
        echo [Redis Launcher] WSL environment detected. Attempting to start Redis within WSL...
        wsl redis-server --daemonize yes >nul 2>nul
        timeout /t 2 /nobreak >nul
    )

    netstat -ano | findstr ":%REDIS_PORT%" >nul
    if %errorlevel% neq 0 (
        if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
            echo [Docker Launcher] Docker Desktop detected. Checking daemon status...
            docker ps >nul 2>nul
            if errorlevel 1 (
                echo [Docker Launcher] Docker daemon is offline. Bootstrapping Docker Desktop...
                start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
                echo [Docker Launcher] Waiting 12 seconds for Docker daemon initialization...
                timeout /t 12 /nobreak >nul
            )
            echo [Docker Launcher] Pulling up Sentinel Redis via docker compose up -d...
            docker compose up -d
            timeout /t 4 /nobreak >nul
        )
    )
)

netstat -ano | findstr ":%REDIS_PORT%" >nul
if %errorlevel% equ 0 (
    echo [OK] Active Redis instance detected on port %REDIS_PORT%.
) else (
    echo [Warning] Redis service is NOT running on port %REDIS_PORT% and auto-start failed.
    echo [Info] System will degrade to local BackgroundTasks for supported operations.
)
exit /b 0

:start_celery_if_redis
netstat -ano | findstr ":%REDIS_PORT%" >nul
if %errorlevel% neq 0 exit /b 0

powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -match '-m celery' -and $_.CommandLine -match 'src.runtime.celery_app' }) { exit 0 } else { exit 1 }" >nul 2>nul
if %errorlevel% equ 0 (
    echo [OK] Celery worker process already detected.
    exit /b 0
)

echo [*] Launching Celery Worker...
start "COLLECTIVE.AI Celery Worker" cmd /k ""%PYTHON_EXE%" -m celery -A src.runtime.celery_app worker --loglevel=info -P threads"
echo [OK] Celery worker dispatch requested.
exit /b 0

:start_backend
netstat -ano | findstr ":%SERVER_PORT%" | findstr "LISTENING" >nul
if %errorlevel% equ 0 (
    echo [OK] Backend API already listening on port %SERVER_PORT%.
    exit /b 0
)

echo [Info] Target Python: %PYTHON_EXE%
echo [Info] Server URL: %SERVER_URL%
start "COLLECTIVE.AI API Server" cmd /k ""%PYTHON_EXE%" main.py"
exit /b 0

:wait_for_api
echo [*] Waiting for backend API health endpoint...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$deadline=(Get-Date).AddSeconds([int]$env:SERVER_STARTUP_TIMEOUT_SECONDS); do { try { $r=Invoke-RestMethod -Uri ($env:SERVER_URL + '/api/config/system-status') -TimeoutSec 2; if ($null -ne $r) { Write-Host '[OK] Backend API health endpoint responded.'; exit 0 } } catch {}; Start-Sleep -Seconds 1 } while ((Get-Date) -lt $deadline); Write-Host '[Error] Backend API health endpoint did not respond before timeout.'; exit 1"
exit /b %errorlevel%

:check_async_health
powershell -NoProfile -ExecutionPolicy Bypass -Command "$last=$null; $deadline=(Get-Date).AddSeconds([int]$env:ASYNC_HEALTH_TIMEOUT_SECONDS); do { try { $last=Invoke-RestMethod -Uri ($env:SERVER_URL + '/api/config/system-status') -TimeoutSec 2; if ($last.redis_connected -and $last.celery_active) { Write-Host ('[OK] Redis connected; Celery active; workers=' + $last.celery_workers_count); exit 0 } } catch {}; Start-Sleep -Seconds 2 } while ((Get-Date) -lt $deadline); if ($last) { Write-Host ('[Warning] redis_connected=' + $last.redis_connected + '; celery_active=' + $last.celery_active + '; workers=' + $last.celery_workers_count) } else { Write-Host '[Warning] Async health status unavailable.' }; exit 1"
exit /b %errorlevel%

:start_frontend
netstat -ano | findstr ":%FRONTEND_PORT%" | findstr "LISTENING" >nul
if %errorlevel% equ 0 (
    echo [OK] Frontend dev server already listening on port %FRONTEND_PORT%.
    exit /b 0
)

if not exist "%FRONTEND_DIR%\package.json" (
    echo [Warning] Frontend package.json not found at %FRONTEND_DIR%. Skipping Vite startup.
    exit /b 0
)

where npm >nul 2>nul
if errorlevel 1 (
    echo [Warning] npm was not found in PATH. Open %SERVER_URL% or start frontend manually.
    exit /b 0
)

echo [*] Launching frontend dev server on %FRONTEND_URL%...
start "COLLECTIVE.AI Frontend" cmd /k "cd /d "%FRONTEND_DIR%" && npm run dev -- --host 127.0.0.1 --port %FRONTEND_PORT%"
exit /b 0
