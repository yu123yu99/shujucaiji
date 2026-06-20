function Stop-ShujucaijiTrackedProcess {
    param([Parameter(Mandatory = $true)][string]$PidFile)

    if (-not (Test-Path $PidFile)) {
        return
    }

    $trackedPid = (Get-Content -LiteralPath $PidFile -TotalCount 1 -ErrorAction SilentlyContinue).Trim()
    if ($trackedPid -match "^\d+$") {
        $process = Get-Process -Id ([int]$trackedPid) -ErrorAction SilentlyContinue
        if ($null -ne $process -and $process.Id -ne $PID) {
            Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
            $process.WaitForExit(5000) | Out-Null
        }
    }

    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
}

function Stop-ShujucaijiServer {
    param([Parameter(Mandatory = $true)][string]$DataRoot)
    Stop-ShujucaijiTrackedProcess -PidFile (Join-Path $DataRoot "server.pid")
}

function Stop-ShujucaijiTray {
    param([Parameter(Mandatory = $true)][string]$DataRoot)
    Stop-ShujucaijiTrackedProcess -PidFile (Join-Path $DataRoot "tray.pid")
}
