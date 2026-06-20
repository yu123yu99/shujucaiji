[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$AppRoot
)

$ErrorActionPreference = "Stop"

function Get-UsablePython {
    $candidates = @(
        @{ Command = "py"; Arguments = @("-3.11") },
        @{ Command = "python"; Arguments = @() }
    )

    foreach ($candidate in $candidates) {
        $command = Get-Command $candidate.Command -ErrorAction SilentlyContinue
        if ($null -eq $command) {
            continue
        }

        $args = @($candidate.Arguments) + @("-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)")
        $process = Start-Process -FilePath $command.Source -ArgumentList $args -NoNewWindow -Wait -PassThru
        if ($process.ExitCode -eq 0) {
            return @{ FilePath = $command.Source; Arguments = $candidate.Arguments }
        }
    }

    return $null
}

function Install-UserPython {
    $pythonVersion = $env:SHUJICAIJI_PYTHON_VERSION
    if ([string]::IsNullOrWhiteSpace($pythonVersion)) {
        $pythonVersion = "3.11.9"
    }

    $installerName = "python-$pythonVersion-amd64.exe"
    $downloadUrl = "https://www.python.org/ftp/python/$pythonVersion/$installerName"
    $downloadPath = Join-Path $env:TEMP $installerName
    $targetDir = Join-Path $env:LOCALAPPDATA "Programs\Python\Python311-shujucaiji"

    if (-not (Test-Path $downloadPath)) {
        Write-Host "[Runtime] Downloading Python $pythonVersion for current user..."
        Invoke-WebRequest -Uri $downloadUrl -OutFile $downloadPath
    }

    Write-Host "[Runtime] Installing Python into $targetDir..."
    $arguments = @(
        "/quiet",
        "InstallAllUsers=0",
        "PrependPath=0",
        "Include_launcher=0",
        "Include_test=0",
        "SimpleInstall=1",
        "TargetDir=$targetDir"
    )
    $process = Start-Process -FilePath $downloadPath -ArgumentList $arguments -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        throw "Python installer exited with code $($process.ExitCode)."
    }

    $pythonExe = Join-Path $targetDir "python.exe"
    if (-not (Test-Path $pythonExe)) {
        throw "Python installation finished but python.exe was not found at $pythonExe."
    }

    return @{ FilePath = $pythonExe; Arguments = @() }
}

function Invoke-Python {
    param(
        [Parameter(Mandatory = $true)]
        [hashtable]$Python,
        [Parameter(Mandatory = $true)]
        [string[]]$Arguments
    )

    $allArguments = @($Python.Arguments) + $Arguments
    $process = Start-Process -FilePath $Python.FilePath -ArgumentList $allArguments -WorkingDirectory $AppRoot -NoNewWindow -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        throw "Python command failed with exit code $($process.ExitCode): $($Arguments -join ' ')"
    }
}

$venvPython = Join-Path $AppRoot ".venv\Scripts\python.exe"
if (Test-Path $venvPython) {
    Write-Host "[Runtime] Existing project virtual environment detected."
    exit 0
}

$python = Get-UsablePython
if ($null -eq $python) {
    $python = Install-UserPython
}

Write-Host "[Runtime] Creating application virtual environment..."
Invoke-Python -Python $python -Arguments @("-m", "venv", (Join-Path $AppRoot ".venv"))

if (-not (Test-Path $venvPython)) {
    throw "Virtual environment was not created at $venvPython."
}

$pipIndexUrl = $env:SHUJICAIJI_PIP_INDEX_URL
if ([string]::IsNullOrWhiteSpace($pipIndexUrl)) {
    $pipIndexUrl = "https://pypi.tuna.tsinghua.edu.cn/simple"
}

$requirementsPath = Join-Path $AppRoot "requirements.txt"
Write-Host "[Runtime] Installing Python dependencies from requirements.txt..."
& $venvPython -m pip install --upgrade pip -i $pipIndexUrl
if ($LASTEXITCODE -ne 0) {
    throw "pip upgrade failed."
}

& $venvPython -m pip install -r $requirementsPath -i $pipIndexUrl
if ($LASTEXITCODE -ne 0) {
    throw "pip install failed."
}

Write-Host "[Runtime] Runtime installation completed."
