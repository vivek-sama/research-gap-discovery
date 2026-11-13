<#
Run the Python test suite offline. Extra arguments go to unittest.

    .\scripts\test.ps1                          # whole suite (about 20 minutes)
    .\scripts\test.ps1 test_acquisition_timeout # one module
    .\scripts\test.ps1 -v test_discovery        # verbose

The interpreter is $env:RESEARCH_PYTHON when set, otherwise the project virtual
environment used by start-dashboard.cmd, otherwise "python" on PATH.
No test makes a live API call. Tests that need the private data/ directory copy
it to a temporary folder and skip when it is absent.
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = $env:RESEARCH_PYTHON
if (-not $python) { $python = Join-Path $env:LOCALAPPDATA "venvs\research-gap-discovery\Scripts\python.exe" }
if (-not (Test-Path $python)) { $python = "python" }
$env:PYTHONPATH = Join-Path $root "src"
Push-Location $root
try {
    $modules = @($args | Where-Object { $_ -notlike "-*" })
    if ($modules.Count -gt 0) {
        $env:PYTHONPATH = $env:PYTHONPATH + ";" + (Join-Path $root "tests")
        & $python -m unittest @args
    } else {
        & $python -m unittest discover -s tests @args
    }
    exit $LASTEXITCODE
} finally { Pop-Location }
