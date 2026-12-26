# Register a Windows Scheduled Task to run Marco's Instagram bot every night at 10:00 PM (local time, on WiFi)
# Run this script from PowerShell in the repository folder.

param(
    [string]$TaskName = "MarcoInstagramBotDaily",
    [string]$RunTime = "22:00"
)

$RepoDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PythonExe = Join-Path $RepoDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = (Get-Command python).Source
}

$Action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "-m bot run" `
    -WorkingDirectory $RepoDir

$Trigger = New-ScheduledTaskTrigger -Daily -At $RunTime
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Daily Instagram feed curation for finishes, facades, and AI (@marcomagdy392)" `
    -Force

Write-Host "Registered daily task '$TaskName' at $RunTime (Mon-Sun) using $PythonExe"
