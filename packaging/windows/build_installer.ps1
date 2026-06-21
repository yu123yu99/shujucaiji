[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$MakensisPath = "",
    [string]$RuntimeSource = "",
    [string]$IconSource = "",
    [bool]$BundleOfflineRuntime = $true,
    [switch]$SkipFrontendBuild,
    [switch]$NoCompile
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$BuildRoot = Join-Path $ProjectRoot "build\windows-installer"
$StagingDir = Join-Path $BuildRoot "staging"
$OutputDir = Join-Path $ProjectRoot "dist"

function Resolve-Version {
    $fallbackVersion = "1.0.4"

    if (-not [string]::IsNullOrWhiteSpace($Version)) {
        return $Version
    }

    try {
        $status = git -C $ProjectRoot status --short 2>$null
        if (-not [string]::IsNullOrWhiteSpace($status)) {
            return $fallbackVersion
        }

        $tag = git -C $ProjectRoot describe --tags --exact-match 2>$null
        if (-not [string]::IsNullOrWhiteSpace($tag)) {
            return $tag.TrimStart("v")
        }
    } catch {
    }

    return $fallbackVersion
}

function Resolve-Makensis {
    if (-not [string]::IsNullOrWhiteSpace($MakensisPath)) {
        if (-not (Test-Path $MakensisPath)) {
            throw "makensis was not found at $MakensisPath."
        }
        return (Resolve-Path $MakensisPath).Path
    }

    $command = Get-Command "makensis" -ErrorAction SilentlyContinue
    if ($null -ne $command) {
        return $command.Source
    }

    $candidates = @(
        "${env:ProgramFiles(x86)}\NSIS\makensis.exe",
        "${env:ProgramFiles(x86)}\NSIS\Bin\makensis.exe",
        "${env:ProgramFiles}\NSIS\makensis.exe",
        "${env:ProgramFiles}\NSIS\Bin\makensis.exe"
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            return $candidate
        }
    }

    throw "NSIS makensis was not found. Install NSIS or pass -MakensisPath."
}

function Resolve-OfflineRuntimeSource {
    $configuredSource = $RuntimeSource
    if ([string]::IsNullOrWhiteSpace($configuredSource)) {
        $configuredSource = $env:SHUJICAIJI_RUNTIME_SOURCE
    }

    if ([string]::IsNullOrWhiteSpace($configuredSource)) {
        $pythonCommand = Get-Command "python" -ErrorAction SilentlyContinue
        if ($null -eq $pythonCommand) {
            throw "Offline runtime source was not provided. Pass -RuntimeSource or set SHUJICAIJI_RUNTIME_SOURCE."
        }
        $configuredSource = (& $pythonCommand.Source -c "import sys; print(sys.prefix)").Trim()
        if ($LASTEXITCODE -ne 0) {
            throw "Unable to resolve the current Python environment."
        }
    }

    if (Test-Path $configuredSource -PathType Leaf) {
        $configuredSource = Split-Path -Parent $configuredSource
    }

    $resolvedSource = (Resolve-Path $configuredSource).Path
    if (-not (Test-Path (Join-Path $resolvedSource "python.exe"))) {
        throw "Offline runtime source does not contain python.exe: $resolvedSource"
    }
    return $resolvedSource
}

function Resolve-ApplicationIconSource {
    $configuredSource = $IconSource
    if ([string]::IsNullOrWhiteSpace($configuredSource)) {
        $configuredSource = $env:SHUJICAIJI_ICON_SOURCE
    }

    if (-not [string]::IsNullOrWhiteSpace($configuredSource)) {
        if (-not (Test-Path $configuredSource)) {
            throw "Application icon source was not found: $configuredSource"
        }
        return (Resolve-Path $configuredSource).Path
    }

    $bundledIcon = Join-Path $PSScriptRoot "assets\app.ico"
    if (Test-Path $bundledIcon) {
        return (Resolve-Path $bundledIcon).Path
    }

    return ""
}

function Copy-RequiredTree {
    param([Parameter(Mandatory = $true)][string]$RelativePath)

    $source = Join-Path $ProjectRoot $RelativePath
    $destination = Join-Path $StagingDir $RelativePath
    if (-not (Test-Path $source)) {
        throw "Required path is missing: $source"
    }
    $parent = Split-Path -Parent $destination
    if ($parent) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }
    Copy-Item -Path $source -Destination $destination -Recurse -Force
}

function Copy-RequiredFile {
    param([Parameter(Mandatory = $true)][string]$RelativePath)

    $source = Join-Path $ProjectRoot $RelativePath
    $destination = Join-Path $StagingDir $RelativePath
    if (-not (Test-Path $source)) {
        throw "Required file is missing: $source"
    }
    $parent = Split-Path -Parent $destination
    if ($parent) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }
    Copy-Item -Path $source -Destination $destination -Force
}

function Write-ApplicationIcon {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [string]$SourcePath = ""
    )

    $parent = Split-Path -Parent $Path
    New-Item -ItemType Directory -Force -Path $parent | Out-Null

    if (-not [string]::IsNullOrWhiteSpace($SourcePath)) {
        Copy-Item -LiteralPath $SourcePath -Destination $Path -Force
        return
    }

    Add-Type -AssemblyName System.Drawing

    $bitmap = New-Object System.Drawing.Bitmap 256, 256
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $background = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(31, 78, 216))
    $whitePen = New-Object System.Drawing.Pen ([System.Drawing.Color]::White), 18
    $whiteBrush = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::White)
    try {
        $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
        $graphics.FillRectangle($background, 0, 0, 256, 256)
        $graphics.FillEllipse($whiteBrush, 57, 52, 142, 48)
        $graphics.DrawLine($whitePen, 66, 76, 66, 178)
        $graphics.DrawLine($whitePen, 190, 76, 190, 178)
        $graphics.DrawArc($whitePen, 57, 101, 142, 48, 0, 180)
        $graphics.DrawArc($whitePen, 57, 151, 142, 48, 0, 180)

        $icon = [System.Drawing.Icon]::FromHandle($bitmap.GetHicon())
        $stream = [System.IO.File]::Open($Path, [System.IO.FileMode]::Create)
        try {
            $icon.Save($stream)
        } finally {
            $stream.Dispose()
            $icon.Dispose()
        }
    } finally {
        $whiteBrush.Dispose()
        $whitePen.Dispose()
        $background.Dispose()
        $graphics.Dispose()
        $bitmap.Dispose()
    }
}

function Copy-OfflinePythonRuntime {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination
    )

    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    Write-Host "[Installer] Copying offline Python runtime from $Source..."
    & robocopy.exe $Source $Destination /E /COPY:DAT /DCOPY:DAT /R:2 /W:1 /XJ /NFL /NDL /NJH /NJS /NP /XD __pycache__ .pytest_cache /XF *.pyc *.pyo
    $robocopyExitCode = $LASTEXITCODE
    if ($robocopyExitCode -gt 7) {
        throw "Offline runtime copy failed with robocopy exit code $robocopyExitCode."
    }
}

function Test-OfflinePythonRuntime {
    param([Parameter(Mandatory = $true)][string]$RuntimeRoot)

    $python = Join-Path $RuntimeRoot "python.exe"
    $runtimePaths = @(
        $RuntimeRoot,
        (Join-Path $RuntimeRoot "Library\bin"),
        (Join-Path $RuntimeRoot "Scripts")
    ) | Where-Object { Test-Path $_ }

    $oldPath = $env:PATH
    $oldPrefix = $env:CONDA_PREFIX
    $oldNoUserSite = $env:PYTHONNOUSERSITE
    try {
        $env:PATH = (($runtimePaths + @($oldPath)) -join ";")
        $env:CONDA_PREFIX = $RuntimeRoot
        $env:PYTHONNOUSERSITE = "1"
        $smokeCode = @"
import pathlib
import sys
expected = pathlib.Path(sys.argv[1]).resolve()
actual = pathlib.Path(sys.prefix).resolve()
assert actual == expected, f'runtime prefix mismatch: {actual} != {expected}'
import yaml, fastapi, uvicorn, websockets, pydantic, requests, httpx, jsonschema
import bs4, pypdf, cv2, numpy, PIL, sqlalchemy, alembic, psycopg2
import onnxruntime, torch, torchvision, multipart, psutil, redis, celery
import boto3, ultralytics, peft, cryptography
print('offline runtime dependency smoke passed')
"@
        & $python -c $smokeCode $RuntimeRoot
        if ($LASTEXITCODE -ne 0) {
            throw "Offline runtime dependency smoke failed with exit code $LASTEXITCODE."
        }
    } finally {
        $env:PATH = $oldPath
        $env:CONDA_PREFIX = $oldPrefix
        $env:PYTHONNOUSERSITE = $oldNoUserSite
    }
}

function Get-StagingSizeKilobytes {
    $size = Get-ChildItem -LiteralPath $StagingDir -Recurse -Force -File |
        Measure-Object -Property Length -Sum
    $bytes = if ($null -eq $size.Sum) { 0 } else { [double]$size.Sum }
    return [long][Math]::Ceiling($bytes / 1KB)
}

$resolvedVersion = Resolve-Version

if (-not $SkipFrontendBuild) {
    Push-Location (Join-Path $ProjectRoot "frontend")
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) {
            throw "Frontend build failed with exit code $LASTEXITCODE."
        }
    } finally {
        Pop-Location
    }
}

$frontendDist = Join-Path $ProjectRoot "frontend\dist"
if (-not (Test-Path $frontendDist)) {
    throw "frontend\dist does not exist. Run npm run build or omit -SkipFrontendBuild."
}

if (Test-Path $StagingDir) {
    Remove-Item -Path $StagingDir -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $StagingDir | Out-Null
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

foreach ($path in @("src", "migrations", "frontend\dist", "packaging\windows\tools")) {
    Copy-RequiredTree -RelativePath $path
}

foreach ($path in @(
    "main.py",
    "config.yaml",
    "requirements.txt",
    "alembic.ini",
    ".env.example",
    "README.md",
    "packaging\windows\StartShujucaiji.cmd"
)) {
    Copy-RequiredFile -RelativePath $path
}

Copy-Item `
    -Path (Join-Path $StagingDir "packaging\windows\StartShujucaiji.cmd") `
    -Destination (Join-Path $StagingDir "StartShujucaiji.cmd") `
    -Force
Copy-Item `
    -Path (Join-Path $StagingDir "packaging\windows\tools") `
    -Destination (Join-Path $StagingDir "tools") `
    -Recurse `
    -Force
Remove-Item -Path (Join-Path $StagingDir "packaging") -Recurse -Force

foreach ($excluded in @("node_modules", "tests", ".pytest_cache", "__pycache__")) {
    Get-ChildItem -Path $StagingDir -Recurse -Force -Directory -Filter $excluded -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force
}

$iconPath = Join-Path $StagingDir "assets\app.ico"
$iconSourcePath = Resolve-ApplicationIconSource
Write-ApplicationIcon -Path $iconPath -SourcePath $iconSourcePath

if ($BundleOfflineRuntime) {
    $runtimeSourcePath = Resolve-OfflineRuntimeSource
    $runtimeDestination = Join-Path $StagingDir ".runtime\python"
    Copy-OfflinePythonRuntime -Source $runtimeSourcePath -Destination $runtimeDestination
    Test-OfflinePythonRuntime -RuntimeRoot $runtimeDestination
}

if ($NoCompile) {
    Write-Host "[Installer] Staging completed at $StagingDir"
    exit 0
}

if (-not $BundleOfflineRuntime) {
    throw "Compiling a distributable installer without the offline runtime is not allowed."
}

$makensis = Resolve-Makensis
$installerScript = Join-Path $PSScriptRoot "installer.nsi"
$estimatedSizeKb = Get-StagingSizeKilobytes
$nsisArgs = @(
    "/INPUTCHARSET",
    "UTF8",
    "/DAPP_VERSION=$resolvedVersion",
    "/DSTAGING_DIR=$StagingDir",
    "/DOUTPUT_DIR=$OutputDir",
    "/DICON_PATH=$iconPath",
    "/DESTIMATED_SIZE_KB=$estimatedSizeKb",
    $installerScript
)

& $makensis @nsisArgs
if ($LASTEXITCODE -ne 0) {
    throw "makensis failed with exit code $LASTEXITCODE."
}

$setupPath = Join-Path $OutputDir "Shujucaiji_Setup_$resolvedVersion.exe"
if (-not (Test-Path $setupPath)) {
    throw "Installer build finished but setup.exe was not found at $setupPath."
}

Write-Host "[Installer] Created $setupPath"
