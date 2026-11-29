# One-time setup on the Windows laptop (run from the repo root, normal PowerShell, no admin needed):
#   powershell -ExecutionPolicy Bypass -File deploy\windows\setup.ps1
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $repo

# Prefer Python 3.12 (what GitHub uses) when installed, otherwise whatever `python` is.
$pyCmd = "python"
try { & py -3.12 --version *> $null; if ($LASTEXITCODE -eq 0) { $pyCmd = "py -3.12" } } catch {}
Write-Host "Using: $pyCmd"
Invoke-Expression "$pyCmd -m venv .venv"
$pip = Join-Path $repo ".venv\Scripts\python.exe"
& $pip -m pip install --upgrade pip

& $pip -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "Pinned versions failed (new Python without wheels, usually Pillow). Retrying with unpinned versions..."
    $names = Get-Content requirements.txt | Where-Object { $_ -match "^\s*[A-Za-z]" } | ForEach-Object { ($_ -split "[=<>~! ]")[0] }
    & $pip -m pip install $names
    if ($LASTEXITCODE -ne 0) { throw "Package install failed" }
}

if (-not (Test-Path ".env")) {
    Copy-Item "deploy\windows\.env.example" ".env"
    Write-Host "Created .env -- open it in Notepad and fill the values yourself."
}
Write-Host "Setup done. Next: fill .env, then run  .\.venv\Scripts\python deploy\windows\check_setup.py"
