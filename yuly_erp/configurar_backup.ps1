$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Abra o ERP desta versao no computador pelo menos uma vez.' }
$script = Join-Path $PSScriptRoot 'backup_onedrive.py'
& $python $script --configurar
if ($LASTEXITCODE -ne 0) { throw 'O primeiro backup precisa ser concluido para agendar os proximos.' }
$action = New-ScheduledTaskAction -Execute $python -Argument ('"' + $script + '"')
$trigger = New-ScheduledTaskTrigger -Daily -At '20:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'Yuly Rios ERP - Backup OneDrive' -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Write-Host 'Backup diario agendado para 20h neste Windows. Mantenha a pasta do programa neste local.'
