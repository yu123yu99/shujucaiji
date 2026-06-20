[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$MakensisPath = "",
    [switch]$SkipFrontendBuild,
    [switch]$NoCompile
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$BuildRoot = Join-Path $ProjectRoot "build\windows-installer"
$StagingDir = Join-Path $BuildRoot "staging"
$OutputDir = Join-Path $ProjectRoot "dist"

function Resolve-Version {
    $fallbackVersion = "1.0.2"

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

function Copy-RequiredTree {
    param(
        [Parameter(Mandatory = $true)][string]$RelativePath
    )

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
    param(
        [Parameter(Mandatory = $true)][string]$RelativePath
    )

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

$resolvedVersion = Resolve-Version

if (-not $SkipFrontendBuild) {
    Push-Location (Join-Path $ProjectRoot "frontend")
    try {
        npm run build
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

if ($NoCompile) {
    Write-Host "[Installer] Staging completed at $StagingDir"
    exit 0
}

$makensis = Resolve-Makensis
$installerScript = Join-Path $PSScriptRoot "installer.nsi"
$nsisArgs = @(
    "/INPUTCHARSET",
    "UTF8",
    "/DAPP_VERSION=$resolvedVersion",
    "/DSTAGING_DIR=$StagingDir",
    "/DOUTPUT_DIR=$OutputDir",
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
