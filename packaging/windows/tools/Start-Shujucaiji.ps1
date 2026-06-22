[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Windows.Forms -ErrorAction SilentlyContinue

function Show-LauncherError {
    param([Parameter(Mandatory = $true)][string]$Message)

    Write-Error $Message
    if ("System.Windows.Forms.MessageBox" -as [type]) {
        [System.Windows.Forms.MessageBox]::Show(
            $Message,
            "数据采集平台启动失败",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Error
        ) | Out-Null
    }
}

function Ensure-Directory {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (-not (Test-Path $Path)) {
        New-Item -ItemType Directory -Force -Path $Path | Out-Null
    }
}

function Read-RuntimeMode {
    param([Parameter(Mandatory = $true)][string]$AppRoot)

    $modeFile = Join-Path $AppRoot "runtime.mode"
    if (-not (Test-Path $modeFile)) {
        return "sqlite"
    }

    $mode = (Get-Content -Path $modeFile -TotalCount 1 -ErrorAction SilentlyContinue).Trim().ToLowerInvariant()
    if ($mode -eq "postgresql") {
        return "postgresql"
    }
    return "sqlite"
}

function Import-DotEnv {
    param([Parameter(Mandatory = $true)][string]$Path)

    if (-not (Test-Path $Path)) {
        return
    }

    foreach ($line in Get-Content -Path $Path) {
        $trimmed = $line.Trim()
        if ($trimmed.Length -eq 0 -or $trimmed.StartsWith("#")) {
            continue
        }
        $parts = $trimmed.Split("=", 2)
        if ($parts.Count -ne 2) {
            continue
        }
        if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($parts[0], "Process"))) {
            [Environment]::SetEnvironmentVariable($parts[0], $parts[1], "Process")
        }
    }
}

function Set-CommonEnvironment {
    param(
        [Parameter(Mandatory = $true)][string]$AppRoot,
        [Parameter(Mandatory = $true)][string]$DataRoot
    )

    $dataDir = Join-Path $DataRoot "data"
    $denoPath = Join-Path $AppRoot ".runtime\deno\deno.exe"
    if (-not (Test-Path -LiteralPath $denoPath -PathType Leaf)) {
        throw "The bundled Deno runtime is missing. Reinstall the platform."
    }
    $denoRoot = Split-Path -Parent $denoPath
    $env:PATH = (@($denoRoot, $env:PATH) -join ";")
    $paths = @{
        "API_KEYS_PATH" = Join-Path $DataRoot "api_keys.yaml"
        "SERVER_HOST" = "127.0.0.1"
        "SERVER_PORT" = "8000"
        "SERVER_STATIC_DIR" = Join-Path $AppRoot "frontend\dist"
        "SERVER_RUN_STARTUP_HEALTH_CHECKS" = "false"
        "SERVER_EXPORT_BBOX_FITTER_ON_STARTUP" = "false"
        "STORAGE_RAW_DATA_DIR" = Join-Path $dataDir "raw"
        "STORAGE_PROCESSED_DATA_DIR" = Join-Path $dataDir "processed"
        "STORAGE_EXPORT_DIR" = Join-Path $dataDir "exports"
        "STORAGE_EXPORT_TEMP_DIR" = Join-Path $dataDir "temp_exports"
        "STORAGE_TEMP_UPLOAD_DIR" = Join-Path $dataDir "temp_uploads"
        "STORAGE_REPORTS_DIR" = Join-Path $dataDir "reports"
        "STORAGE_MODEL_DIR" = Join-Path $dataDir "models"
        "STORAGE_LOGS_DIR" = Join-Path $dataDir "logs"
        "STORAGE_RUNS_DIR" = Join-Path $dataDir "runs"
        "STORAGE_PIPELINE_MANIFEST_DIR" = Join-Path $dataDir "runs\pipeline_manifests"
        "STORAGE_DATASET_VERSION_DIR" = Join-Path $dataDir "runs\dataset_versions"
        "DATABASE_BACKUP_DIR" = Join-Path $dataDir "backups"
        "DATABASE_SHARED_MEMORY_LOCK_FILE" = Join-Path $dataDir "locks\shared_memory.lock"
        "PRELABEL_LOCK_FILE" = Join-Path $dataDir "locks\prelabel.lock"
        "SHUJICAIJI_DESKTOP_MODE" = "1"
        "SHUJICAIJI_DENO_PATH" = $denoPath
    }

    foreach ($entry in $paths.GetEnumerator()) {
        [Environment]::SetEnvironmentVariable($entry.Key, [string]$entry.Value, "Process")
    }

    foreach ($directory in @(
        $DataRoot,
        $dataDir,
        (Join-Path $dataDir "raw"),
        (Join-Path $dataDir "processed"),
        (Join-Path $dataDir "exports"),
        (Join-Path $dataDir "temp_exports"),
        (Join-Path $dataDir "temp_uploads"),
        (Join-Path $dataDir "reports"),
        (Join-Path $dataDir "models"),
        (Join-Path $dataDir "logs"),
        (Join-Path $dataDir "runs"),
        (Join-Path $dataDir "runs\pipeline_manifests"),
        (Join-Path $dataDir "runs\dataset_versions"),
        (Join-Path $dataDir "locks")
    )) {
        Ensure-Directory -Path $directory
    }
}

function Ensure-PythonRuntime {
    param([Parameter(Mandatory = $true)][string]$AppRoot)

    $runtimeRoot = Join-Path $AppRoot ".runtime\python"
    $runtimePython = Join-Path $runtimeRoot "python.exe"
    $runtimePaths = @(
        $runtimeRoot,
        (Join-Path $runtimeRoot "Library\bin"),
        (Join-Path $runtimeRoot "Scripts")
    ) | Where-Object { Test-Path $_ }

    $env:PATH = (($runtimePaths + @($env:PATH)) -join ";")
    $env:CONDA_PREFIX = $runtimeRoot
    $env:PYTHONNOUSERSITE = "1"

    $installer = Join-Path $AppRoot "tools\Install-ShujucaijiRuntime.ps1"
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -AppRoot $AppRoot | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "Runtime bootstrap failed with exit code $LASTEXITCODE."
    }
    if (-not (Test-Path $runtimePython)) {
        throw "Runtime verification finished but the bundled Python executable was not found."
    }
    return $runtimePython
}

function Test-PlatformHealth {
    param([Parameter(Mandatory = $true)][string]$ServerUrl)

    try {
        $response = Invoke-RestMethod -Uri "$ServerUrl/api/config/system-status" -TimeoutSec 2
        return $null -ne $response
    } catch {
        return $false
    }
}

function Start-ServerAndOpen {
    param(
        [Parameter(Mandatory = $true)][string]$AppRoot,
        [Parameter(Mandatory = $true)][string]$DataRoot
    )

    $python = Ensure-PythonRuntime -AppRoot $AppRoot
    [Environment]::SetEnvironmentVariable(
        "RUNTIME_ENVIRONMENT_PYTHON_EXECUTABLE_PATH",
        $python,
        "Process"
    )
    $serverUrl = "http://127.0.0.1:$env:SERVER_PORT"
    $pidFile = Join-Path $DataRoot "server.pid"
    $serverProcess = $null

    if (-not (Test-PlatformHealth -ServerUrl $serverUrl)) {
        $logsDir = Join-Path $DataRoot "data\logs"
        Ensure-Directory -Path $logsDir
        $stdoutLog = Join-Path $logsDir "desktop-server.out.log"
        $stderrLog = Join-Path $logsDir "desktop-server.err.log"

        $serverProcess = Start-Process `
            -FilePath $python `
            -ArgumentList @("main.py") `
            -WorkingDirectory $AppRoot `
            -WindowStyle Hidden `
            -RedirectStandardOutput $stdoutLog `
            -RedirectStandardError $stderrLog `
            -PassThru
        Set-Content -LiteralPath $pidFile -Value $serverProcess.Id -Encoding Ascii
    }

    $deadline = (Get-Date).AddSeconds(90)
    do {
        if (Test-PlatformHealth -ServerUrl $serverUrl) {
            if ($env:SHUJICAIJI_SKIP_BROWSER -ne "1") {
                Start-Process "$serverUrl/"
            }
            return
        }
        if ($null -ne $serverProcess -and $serverProcess.HasExited) {
            throw "The platform server exited during startup. Check logs under $DataRoot\data\logs."
        }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $deadline)

    throw "The platform did not become ready within 90 seconds. Check logs under $DataRoot\data\logs."
}

function Start-SqliteMode {
    param(
        [Parameter(Mandatory = $true)][string]$AppRoot,
        [Parameter(Mandatory = $true)][string]$DataRoot
    )

    [Environment]::SetEnvironmentVariable("DATABASE_DB_TYPE", "sqlite", "Process")
    [Environment]::SetEnvironmentVariable("DATABASE_ALLOW_SQLITE_FALLBACK", "true", "Process")
    [Environment]::SetEnvironmentVariable("DATABASE_SQLITE_PATH", (Join-Path $DataRoot "data\database.db"), "Process")
    [Environment]::SetEnvironmentVariable("RUNTIME_ENVIRONMENT_DATABASE_EXPECTED_TYPE", "sqlite", "Process")
    Start-ServerAndOpen -AppRoot $AppRoot -DataRoot $DataRoot
}

function Start-PostgreSqlMode {
    param(
        [Parameter(Mandatory = $true)][string]$AppRoot,
        [Parameter(Mandatory = $true)][string]$DataRoot
    )

    $envPath = Join-Path $DataRoot ".env"
    if (-not (Test-Path $envPath)) {
        $template = Join-Path $AppRoot ".env.example"
        if (Test-Path $template) {
            Copy-Item -Path $template -Destination $envPath -Force
        } else {
            @(
                "DATABASE_HOST=127.0.0.1",
                "DATABASE_PORT=5432",
                "DATABASE_USER=postgres",
                "DATABASE_PASSWORD=CHANGE_ME",
                "DATABASE_NAME=shujucaiji",
                "REDIS_URL=redis://127.0.0.1:6379/0"
            ) | Set-Content -Path $envPath -Encoding UTF8
        }
        Start-Process notepad.exe $envPath
        throw "Professional mode requires a PostgreSQL/Redis .env file. A template was created at $envPath; fill it in and start again."
    }

    Import-DotEnv -Path $envPath
    [Environment]::SetEnvironmentVariable("DATABASE_DB_TYPE", "postgresql", "Process")
    [Environment]::SetEnvironmentVariable("DATABASE_ALLOW_SQLITE_FALLBACK", "false", "Process")
    [Environment]::SetEnvironmentVariable("RUNTIME_ENVIRONMENT_DATABASE_EXPECTED_TYPE", "postgresql", "Process")

    if ([string]::IsNullOrWhiteSpace($env:DATABASE_URL) -and [string]::IsNullOrWhiteSpace($env:DATABASE_PASSWORD)) {
        Start-Process notepad.exe $envPath
        throw "Professional mode requires DATABASE_PASSWORD or DATABASE_URL in $envPath."
    }

    Start-ServerAndOpen -AppRoot $AppRoot -DataRoot $DataRoot
}

try {
    $appRoot = Split-Path -Parent $PSScriptRoot
    $dataRoot = Join-Path $env:LOCALAPPDATA "ShujucaijiPlatformData"
    Set-Location $appRoot
    Set-CommonEnvironment -AppRoot $appRoot -DataRoot $dataRoot

    $mode = Read-RuntimeMode -AppRoot $appRoot
    if ($mode -eq "postgresql") {
        Start-PostgreSqlMode -AppRoot $appRoot -DataRoot $dataRoot
    } else {
        Start-SqliteMode -AppRoot $appRoot -DataRoot $dataRoot
    }
} catch {
    Show-LauncherError -Message $_.Exception.Message
    exit 1
}
