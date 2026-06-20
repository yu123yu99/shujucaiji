[CmdletBinding()]
param([switch]$IncludeTray)

$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "Shujucaiji-ProcessControl.ps1")

$dataRoot = Join-Path $env:LOCALAPPDATA "ShujucaijiPlatformData"
Stop-ShujucaijiServer -DataRoot $dataRoot
if ($IncludeTray) {
    Stop-ShujucaijiTray -DataRoot $dataRoot
}
