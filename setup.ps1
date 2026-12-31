# Gets the helper ready on a new computer. Safe to run again: it keeps your progress.
param([switch]$NoShortcut)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Stop-Setup($text) { Write-Host "`n$text" -ForegroundColor Yellow; exit 1 }
function Invoke-Step($text, $block) {
    Write-Host "`n$text" -ForegroundColor Green
    & $block
    if ($LASTEXITCODE) { Stop-Setup "That step failed. Run setup again, and if it keeps failing send the lines above." }
}
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    Stop-Setup "Node.js is missing. Run this, close the window, then run setup again:`n  winget install OpenJS.NodeJS.LTS"
}
# Python 3.12, wherever it was installed.
$ErrorActionPreference = 'Continue'
$base = $null
foreach ($try in @(@('py', '-3.12'), @('python'), @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"), @("$env:ProgramFiles\Python312\python.exe"))) {
    if ($base -or -not (Get-Command $try[0] -ErrorAction SilentlyContinue)) { continue }
    $rest = @($try | Select-Object -Skip 1)
    $found = & $try[0] @rest -c "import sys; print(sys.executable if sys.version_info[:2] == (3, 12) else '')" 2>$null
    if ($LASTEXITCODE -eq 0 -and $found) { $base = "$found".Trim() }
}
if (-not $base) { Stop-Setup "Python 3.12 is missing. Run this, close the window, then run setup again:`n  winget install Python.Python.3.12" }

$ErrorActionPreference = 'Continue'      # programs print notes that are not errors
$python = '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { Invoke-Step '1 of 4: making its own Python' { & $base -m venv .venv } }
Invoke-Step '2 of 4: getting the parts it needs' { & $python -m pip install --quiet --disable-pip-version-check -r requirements.txt }
Invoke-Step '3 of 4: small reader for the guide' { Push-Location tools; npm.cmd install --silent --no-package-lock --no-audit --no-fund; Pop-Location }
Invoke-Step '4 of 4: map, quests, loot and prices (a few minutes the first time)' { & $python -m gzwhelper.build_data | Out-Null; if (-not $LASTEXITCODE) { & $python tools\get_prices.py } }
if (-not $NoShortcut) {
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Gray Zone helper.lnk'))
    $link.TargetPath = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
    $link.Arguments = '-m gzwhelper.app'
    $link.WorkingDirectory = $PSScriptRoot
    $link.IconLocation = Join-Path $PSScriptRoot 'gzwhelper\app.ico'
    $link.Save()
}
Write-Host "`nReady. Start it with the 'Gray Zone helper' shortcut on the desktop." -ForegroundColor Green
