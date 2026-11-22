<#
.SYNOPSIS
Start the HTTP tester in this terminal. Press Ctrl+C to stop it.
.EXAMPLE
.\scripts\start-tester.ps1
.EXAMPLE
.\scripts\start-tester.ps1 -Port 8010 -BindAddress 127.0.0.1
.EXAMPLE
.\scripts\start-tester.ps1 -Python 'C:\Python313\python.exe'
.EXAMPLE
$env:POD_SYSTEM_URLS = 'https://team.example/system'
.\scripts\start-tester.ps1
.NOTES
Prefers this backend's .venv unless -Python is supplied. Existing target URL
environment variables are preserved. Install requirements.txt first.
Runs in the foreground without installing packages or changing execution policy.
#>
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)][int]$Port = 8001,
    [ValidateNotNullOrEmpty()][string]$BindAddress = '127.0.0.1',
    [ValidateNotNullOrEmpty()][string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$backendRoot = Split-Path -Parent $PSScriptRoot
$pythonChoice = $Python
if (-not $PSBoundParameters.ContainsKey('Python')) {
    $venvPython = Join-Path $backendRoot '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $venvPython -PathType Leaf) { $pythonChoice = $venvPython }
}
try {
    $pythonExecutable = (Get-Command -Name $pythonChoice -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
}
catch {
    throw "Python was not found: $pythonChoice. Install Python 3.10+ or supply -Python with its executable path."
}

# Package imports only: no application import, database creation, or HTTP calls.
$dependencyCheck = @'
import importlib
from pathlib import Path
import sys
if sys.version_info < (3, 10):
    print('Python 3.10 or newer is required: ' + sys.executable, file=sys.stderr)
    raise SystemExit(2)
modules = ('flask', 'fastapi', 'uvicorn', 'httpx', 'python_multipart', 'yaml',
           'a2wsgi', 'mutagen', 'PIL', 'numpy', 'imageio_ffmpeg', 'reedsolo')
failures = []
for module in modules:
    try:
        importlib.import_module(module)
    except Exception as exc:
        failures.append(module + ': ' + type(exc).__name__ + ': ' + str(exc))
if failures:
    print('Missing or unusable dependencies for ' + sys.executable + ':', file=sys.stderr)
    for failure in failures:
        print('  ' + failure, file=sys.stderr)
    quote = lambda value: "'" + str(value).replace("'", "''") + "'"
    requirements = Path(sys.argv[1]) / 'requirements.txt'
    print('Install with this interpreter before launching:', file=sys.stderr)
    print('  & ' + quote(sys.executable) + ' -m pip install -r ' + quote(requirements), file=sys.stderr)
    raise SystemExit(2)
'@
try {
    $dependencyCheck | & $pythonExecutable -B - $backendRoot
    $dependencyExit = $LASTEXITCODE
}
catch {
    throw "Unable to run Python at $pythonExecutable. Supply -Python with a working executable path."
}
if ($dependencyExit -ne 0) { throw 'Dependency preflight failed. Use the installation command above, then launch again.' }

$aimarkSystem = 'http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system'
$companionSystem = 'https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system'
$oldPodUrls = [Environment]::GetEnvironmentVariable('POD_SYSTEM_URLS', 'Process')
$oldOwnUrls = [Environment]::GetEnvironmentVariable('OWN_SYSTEM_URLS', 'Process')
$setPodDefault = $null -eq $oldPodUrls
$setOwnDefault = $null -eq $oldOwnUrls
if ($setPodDefault) { $env:POD_SYSTEM_URLS = "$aimarkSystem,$companionSystem" }
if ($setOwnDefault) { $env:OWN_SYSTEM_URLS = $aimarkSystem }
$displayAddress = $BindAddress
if ($displayAddress -eq '0.0.0.0') { $displayAddress = '127.0.0.1' }
if ($displayAddress -eq '::') { $displayAddress = '::1' }
if ($displayAddress.Contains(':')) { $displayAddress = "[$displayAddress]" }
Push-Location -LiteralPath $backendRoot
try {
    Write-Host "Starting tester with $pythonExecutable"
    Write-Host "API docs: http://${displayAddress}:$Port/docs"
    Write-Host 'Keep this terminal open. Press Ctrl+C to stop the tester.'
    & $pythonExecutable -m uvicorn tester_service.api:app --host $BindAddress --port $Port
    if ($LASTEXITCODE -notin @(0, 130, -1073741510)) { throw "The tester exited with status $LASTEXITCODE. Review the server output above." }
}
finally {
    Pop-Location
    # Avoid leaving launcher-supplied defaults in the caller's environment.
    if ($setPodDefault) { [Environment]::SetEnvironmentVariable('POD_SYSTEM_URLS', $oldPodUrls, 'Process') }
    if ($setOwnDefault) { [Environment]::SetEnvironmentVariable('OWN_SYSTEM_URLS', $oldOwnUrls, 'Process') }
}
