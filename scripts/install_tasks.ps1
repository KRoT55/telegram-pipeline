<#
.SYNOPSIS
  Registers both bots in Windows Task Scheduler so they start automatically and restart on failure.

.DESCRIPTION
  Default mode: start at user logon, in a visible console window. No admin rights required.
  -Background:  start at system boot, no window, works without anyone logged in (S4U).
                Requires an elevated (Run as Administrator) PowerShell.
  -Uninstall:   remove the tasks.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1
  powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1 -Background
  powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1 -Uninstall
#>
param(
    [switch]$Background,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$tasks = [ordered]@{
    'TelegramPipeline-Downloader' = 'run_downloader.bat'
    'TelegramPipeline-Publisher'  = 'run_publisher.bat'
}
$user = "$env:USERDOMAIN\$env:USERNAME"

foreach ($name in $tasks.Keys) {
    $existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($existing) {
        Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
        Write-Host "Removed task $name"
    }
    if ($Uninstall) { continue }

    $bat = Join-Path $PSScriptRoot $tasks[$name]
    $action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"$bat`"" -WorkingDirectory $root

    if ($Background) {
        $trigger = New-ScheduledTaskTrigger -AtStartup
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited
    } else {
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    }
    # Give the network a moment after boot/logon.
    $trigger.Delay = 'PT30S'

    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
        -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew

    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger `
        -Principal $principal -Settings $settings `
        -Description "Telegram pipeline: $($tasks[$name]) (auto-restart)" | Out-Null
    Start-ScheduledTask -TaskName $name
    Write-Host "Installed and started task $name"
}

if (-not $Uninstall) {
    Write-Host ''
    Write-Host 'Done. Check status:  Get-ScheduledTask TelegramPipeline-*'
    Write-Host "Logs:               $root\logs"
}
