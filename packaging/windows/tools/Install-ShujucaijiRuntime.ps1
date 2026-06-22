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
$denoRoot = Join-Path $AppRoot ".runtime\deno"
$denoExecutable = Join-Path $denoRoot "deno.exe"

if (-not (Test-Path $runtimePython)) {
    throw "The bundled Python runtime is missing: $runtimePython. Reinstall the platform."
}

Set-BundledRuntimeEnvironment -RuntimeRoot $runtimeRoot
$env:PATH = (@($denoRoot, $env:PATH) -join ";")
$env:SHUJICAIJI_DENO_PATH = $denoExecutable

if (-not (Test-Path -LiteralPath $denoExecutable -PathType Leaf)) {
    throw "The bundled Deno runtime is missing: $denoExecutable. Reinstall the platform."
}
& $denoExecutable --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "The bundled Deno runtime failed its version check. Reinstall the platform."
}

& $runtimePython -c "import fastapi, playwright, uvicorn, sqlalchemy, yaml, yt_dlp, yt_dlp_ejs, imageio_ffmpeg; assert __import__('pathlib').Path(imageio_ffmpeg.get_ffmpeg_exe()).is_file()"
if ($LASTEXITCODE -ne 0) {
    throw "The bundled Python runtime failed its dependency check. Reinstall the platform."
}

Write-Host "[Runtime] The bundled Python runtime is ready."
