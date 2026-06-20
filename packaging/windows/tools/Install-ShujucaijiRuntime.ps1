[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$AppRoot
)

$ErrorActionPreference = "Stop"

function Set-BundledRuntimeEnvironment {
    param([Parameter(Mandatory = $true)][string]$RuntimeRoot)

    $runtimePaths = @(
        $RuntimeRoot,
        (Join-Path $RuntimeRoot "Library\bin"),
        (Join-Path $RuntimeRoot "Scripts")
    ) | Where-Object { Test-Path $_ }

    $env:PATH = (($runtimePaths + @($env:PATH)) -join ";")
    $env:CONDA_PREFIX = $RuntimeRoot
    $env:PYTHONNOUSERSITE = "1"
}

$runtimeRoot = Join-Path $AppRoot ".runtime\python"
$runtimePython = Join-Path $AppRoot ".runtime\python\python.exe"

if (-not (Test-Path $runtimePython)) {
    throw "The bundled Python runtime is missing: $runtimePython. Reinstall the platform."
}

Set-BundledRuntimeEnvironment -RuntimeRoot $runtimeRoot

& $runtimePython -c "import fastapi, uvicorn, sqlalchemy, yaml"
if ($LASTEXITCODE -ne 0) {
    throw "The bundled Python runtime failed its dependency check. Reinstall the platform."
}

Write-Host "[Runtime] The bundled Python runtime is ready."
