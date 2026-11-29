# Called by Task Scheduler every 5 minutes:  run_shadow.ps1 nse|mcx
param([Parameter(Mandatory = $true)][ValidateSet("nse", "mcx")][string]$Market)
$ErrorActionPreference = "Continue"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$py = Join-Path $repo ".venv\Scripts\python.exe"
$home_dir = if ($env:SHADOW_HOME) { $env:SHADOW_HOME } else { Join-Path $env:USERPROFILE "scanner_shadow" }
New-Item -ItemType Directory -Force -Path $home_dir | Out-Null
$log = Join-Path $home_dir "scheduler.log"
$stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
Add-Content $log "$stamp start $Market"
& $py (Join-Path $repo "deploy\shadow\shadow_runner.py") $Market *>> $log
Add-Content $log "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') end $Market rc=$LASTEXITCODE"
