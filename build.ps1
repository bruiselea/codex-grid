$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Python)) {
    $Python = Join-Path (Split-Path -Parent $ProjectRoot) ".venv\Scripts\python.exe"
}

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python environment missing. Follow the build steps in README.md."
}

Push-Location $ProjectRoot
try {
    & $Python -m unittest discover -s tests -v
    if ($LASTEXITCODE -ne 0) { throw "テストに失敗しました" }
    & $Python -m PyInstaller --noconfirm --clean --windowed --onedir --name CodexGrid main.py
    if ($LASTEXITCODE -ne 0) { throw "EXEビルドに失敗しました" }
    Write-Host "Built: $ProjectRoot\dist\CodexGrid\CodexGrid.exe"
}
finally {
    Pop-Location
}
