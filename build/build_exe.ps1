$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

python -m pip install --quiet -r src/requirements.txt pyinstaller
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

python -m PyInstaller --noconfirm --clean --distpath dist --workpath build/work build/agent-penguin.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$out = Join-Path $root "dist\AgentPenguin"
Compress-Archive -Path $out -DestinationPath (Join-Path $root "dist\AgentPenguin-windows.zip") -Force
Write-Host "Built $out and dist\AgentPenguin-windows.zip"
exit 0
