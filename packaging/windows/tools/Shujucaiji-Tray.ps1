[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
. (Join-Path $PSScriptRoot "Shujucaiji-ProcessControl.ps1")

$script:AppRoot = Split-Path -Parent $PSScriptRoot
$script:DataRoot = Join-Path $env:LOCALAPPDATA "ShujucaijiPlatformData"
$script:ServerUrl = "http://127.0.0.1:8000"
$script:PidFile = Join-Path $script:DataRoot "server.pid"
$script:TrayPidFile = Join-Path $script:DataRoot "tray.pid"

function Get-Utf8Text {
    param([Parameter(Mandatory = $true)][string]$Base64)
    return [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($Base64))
}

function Start-ShujucaijiServer {
    $launcher = Join-Path $PSScriptRoot "Start-Shujucaiji.ps1"
    $quotedLauncher = '"' + $launcher + '"'
    Start-Process `
        -FilePath "powershell.exe" `
        -ArgumentList @("-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-File", $quotedLauncher) `
        -WindowStyle Hidden | Out-Null
}

function Open-ShujucaijiPlatform {
    Start-Process "$script:ServerUrl/"
}

$openLabel = "$(Get-Utf8Text -Base64 '5omT5byA5bmz5Y+w') / Open Platform"
$startLabel = "$(Get-Utf8Text -Base64 '5ZCv5Yqo5bmz5Y+w') / Start Platform"
$stopLabel = "$(Get-Utf8Text -Base64 '5YGc5q2i5bmz5Y+w') / Stop Platform"
$exitLabel = "$(Get-Utf8Text -Base64 '6YCA5Ye65omY55uY') / Exit Tray"
$appTitle = Get-Utf8Text -Base64 "5pWw5o2u6YeH6ZuG5bmz5Y+w"
$startupMessage = Get-Utf8Text -Base64 "5bmz5Y+w5q2j5Zyo5ZCO5Y+w5ZCv5Yqo77yM5Y+M5Ye75Zu+5qCH5Y2z5Y+v5omT5byA44CC"

if (-not (Test-Path $script:DataRoot)) {
    New-Item -ItemType Directory -Force -Path $script:DataRoot | Out-Null
}
Set-Content -LiteralPath $script:TrayPidFile -Value $PID -Encoding Ascii

$contextMenu = New-Object System.Windows.Forms.ContextMenuStrip
$openItem = $contextMenu.Items.Add($openLabel)
$startItem = $contextMenu.Items.Add($startLabel)
$stopItem = $contextMenu.Items.Add($stopLabel)
$contextMenu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator)) | Out-Null
$exitItem = $contextMenu.Items.Add($exitLabel)

$notifyIcon = New-Object System.Windows.Forms.NotifyIcon
$notifyIcon.Text = $appTitle
$notifyIcon.ContextMenuStrip = $contextMenu

$iconPath = Join-Path $script:AppRoot "assets\app.ico"
$applicationIcon = $null
if (Test-Path $iconPath) {
    $iconStream = [System.IO.File]::OpenRead($iconPath)
    try {
        $loadedIcon = New-Object System.Drawing.Icon($iconStream)
        $applicationIcon = $loadedIcon.Clone()
        $loadedIcon.Dispose()
    } finally {
        $iconStream.Dispose()
    }
    $notifyIcon.Icon = $applicationIcon
} else {
    $notifyIcon.Icon = [System.Drawing.SystemIcons]::Application
}

$openItem.Add_Click({ Open-ShujucaijiPlatform })
$startItem.Add_Click({ Start-ShujucaijiServer })
$stopItem.Add_Click({ Stop-ShujucaijiServer -DataRoot $script:DataRoot })
$notifyIcon.Add_DoubleClick({ Open-ShujucaijiPlatform })
$exitItem.Add_Click({
    $notifyIcon.Visible = $false
    [System.Windows.Forms.Application]::Exit()
})

$notifyIcon.Visible = $true
$notifyIcon.ShowBalloonTip(2500, $appTitle, $startupMessage, [System.Windows.Forms.ToolTipIcon]::Info)
Start-ShujucaijiServer

try {
    [System.Windows.Forms.Application]::Run()
} finally {
    Remove-Item -LiteralPath $script:TrayPidFile -Force -ErrorAction SilentlyContinue
    $notifyIcon.Visible = $false
    $notifyIcon.Dispose()
    if ($null -ne $applicationIcon) {
        $applicationIcon.Dispose()
    }
    $contextMenu.Dispose()
}
