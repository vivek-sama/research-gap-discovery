<#
Compare the current behavior fingerprint with a saved baseline.

    python scripts\fingerprint.py > ..\fingerprint-baseline.txt   # once, before a change
    .\scripts\check.ps1 ..\fingerprint-baseline.txt               # after each change

Exits 0 when the output is identical and 1 when any line differs. Offline and
read-only; see scripts\fingerprint.py. Keep baselines outside the repository.
#>
param([Parameter(Mandatory = $true)][string]$Baseline)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = $env:RESEARCH_PYTHON
if (-not $python) { $python = Join-Path $env:LOCALAPPDATA "venvs\research-gap-discovery\Scripts\python.exe" }
if (-not (Test-Path $python)) { $python = "python" }
$current = [System.IO.Path]::GetTempFileName()
try {
    $process = Start-Process -FilePath $python -ArgumentList @((Join-Path $root "scripts\fingerprint.py")) -NoNewWindow -Wait -PassThru -RedirectStandardOutput $current
    if ($process.ExitCode -ne 0) { Write-Output "fingerprint.py failed with exit code $($process.ExitCode)"; exit 2 }
    $a = (Get-FileHash -Algorithm SHA256 $current).Hash
    $b = (Get-FileHash -Algorithm SHA256 $Baseline).Hash
    if ($a -eq $b) { Write-Output "Fingerprint identical to baseline ($a)"; exit 0 }
    Write-Output "Fingerprint DIFFERS from baseline. Changed lines:"
    Compare-Object (Get-Content $Baseline) (Get-Content $current) | Select-Object -First 40 | Format-Table -AutoSize | Out-String | Write-Output
    exit 1
} finally { Remove-Item $current -ErrorAction SilentlyContinue }
