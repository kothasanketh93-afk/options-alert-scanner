# Registers the two shadow tasks (Mon-Fri, every 5 min). Run once after .env is filled and check_setup passes:
#   powershell -ExecutionPolicy Bypass -File deploy\windows\install_tasks.ps1
# Remove them any time:  powershell -ExecutionPolicy Bypass -File deploy\windows\install_tasks.ps1 -Remove
param([switch]$Remove)
$names = "ScannerShadow-NSE", "ScannerShadow-MCX"
if ($Remove) { foreach ($n in $names) { Unregister-ScheduledTask -TaskName $n -Confirm:$false -ErrorAction SilentlyContinue }; Write-Host "Removed."; return }

$script = Join-Path $PSScriptRoot "run_shadow.ps1"
function Add-Shadow($name, $market, $start, $hours, $minutes) {
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`" $market"
    $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $start
    $rep = New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Hours $hours -Minutes $minutes)
    $trigger.Repetition = $rep.Repetition
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "Registered $name ($market) from $start"
}
# NSE: 09:17 -> ~15:32 (the scanner's own session window decides what actually runs)
Add-Shadow "ScannerShadow-NSE" "nse" "09:17" 6 15
# MCX: 17:00 -> 23:30 (confirm the code's real MCX cutoff before relying on the last runs)
Add-Shadow "ScannerShadow-MCX" "mcx" "17:00" 6 30
Write-Host "Done. Check: Get-ScheduledTask ScannerShadow-*"
