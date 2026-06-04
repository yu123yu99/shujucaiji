@echo off
rem COLLECTIVE.AI Platform Launcher
rem Avoid using double colon (::) inside parentheses as it causes fatal syntax errors in CMD.

title COLLECTIVE.AI Platform Launcher
color 0B

echo ==========================================================
echo           COLLECTIVE.AI PLATFORM ENGINE LAUNCHER
echo ==========================================================
echo [*] Phase 1: Diagnostics and Redis detection...

if "%PYTHON_EXE%"=="" set "PYTHON_EXE=D:\Anaconda3\envs\shujucaiji\python.exe"
if "%POSTGRES_HOME%"=="" set "POSTGRES_HOME=D:\PostgreSQL"
if "%DATABASE_PASSWORD%"=="" (
    echo [Warning] DATABASE_PASSWORD is not set. PostgreSQL startup may fail.
    echo [Info] Set it before launch, for example: set "DATABASE_PASSWORD=your_password"
)

rem Detect local PostgreSQL service on port 5432 and try to start it from POSTGRES_HOME.
netstat -ano | findstr 5432 >nul
if %errorlevel% neq 0 (
    if exist "%POSTGRES_HOME%\bin\pg_ctl.exe" (
        if "%PGDATA%"=="" set "PGDATA=%POSTGRES_HOME%\data"
        echo [PostgreSQL Launcher] PostgreSQL not detected on 5432. Starting from %POSTGRES_HOME%...
        "%POSTGRES_HOME%\bin\pg_ctl.exe" start -D "%PGDATA%" -l "%POSTGRES_HOME%\postgresql.log"
        timeout /t 3 /nobreak >nul
    ) else (
        echo [Warning] PostgreSQL is not running and pg_ctl.exe was not found under %POSTGRES_HOME%.
    )
)

rem Detect local Redis service on port 6379
netstat -ano | findstr 6379 >nul
if %errorlevel% neq 0 (
    echo [Info] Redis not running on port 6379. Attempting to auto-start local Redis...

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

        rem Check if Redis port is still down and try Docker Desktop fallback
        netstat -ano ^| findstr 6379 >nul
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
)

netstat -ano | findstr 6379 >nul
if %errorlevel% equ 0 (
    echo [OK] Active Redis instance detected on port 6379.
    echo [*] Launching Celery Worker...

    start "COLLECTIVE.AI Celery Worker" cmd /k ""%PYTHON_EXE%" -m celery -A src.trainer.celery_app.celery_app worker --loglevel=info -P threads"
    echo [OK] Celery worker cluster dispatched successfully.
) else (
    echo [Warning] Redis service is NOT running on port 6379 and auto-start failed.
    echo [Info] System will automatically degrade to BackgroundTasks local thread pool mode.
)

echo [*] Phase 2: Launching main platform server...
echo [Info] Target Environment: %PYTHON_EXE%
echo [Info] Server Port: 8000

rem Open browser to access local dashboard
start "" "http://127.0.0.1:8000"

rem Launch the main python server.
rem main.py has surgical process cleaner which frees 8000 port by itself.
"%PYTHON_EXE%" main.py

echo ==========================================================
echo [!] Server exited. Thank you for using COLLECTIVE.AI!
echo ==========================================================
pause
