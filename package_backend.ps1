# Callrizer Backend Packaging Script (PowerShell)
# Builds a standalone Windows one-folder distribution using PyInstaller

$ErrorActionPreference = "Stop"

$ProjectRoot = $PSScriptRoot
if (-not $ProjectRoot) {
    $ProjectRoot = Get-Location
}

$BackendDir = Join-Path $ProjectRoot "backend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$PyInstaller = Join-Path $BackendDir ".venv\Scripts\pyinstaller.exe"
$SpecFile = Join-Path $BackendDir "callrizer_backend.spec"
$DistDir = Join-Path $BackendDir "dist"
$BuildDir = Join-Path $BackendDir "build"
$TargetExe = Join-Path $DistDir "callrizer-backend\callrizer-backend.exe"

Write-Host "=================================================================" -ForegroundColor Cyan
Write-Host " CALLRIZER BACKEND PRODUCTION PACKAGER (PyInstaller One-Folder) " -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor Cyan

# 1. Check Python virtual environment
if (-not (Test-Path $VenvPython)) {
    Write-Error "Virtual environment Python not found at: $VenvPython"
    exit 1
}

# 2. Check PyInstaller
if (-not (Test-Path $PyInstaller)) {
    Write-Host "Installing PyInstaller into backend virtual environment..." -ForegroundColor Yellow
    & $VenvPython -m pip install "pyinstaller>=6.11.0"
}

# 3. Clean prior build artifacts
Write-Host "[1/4] Cleaning previous build and dist directories..." -ForegroundColor Yellow
if (Test-Path $BuildDir) {
    Remove-Item -Recurse -Force $BuildDir
}
if (Test-Path (Join-Path $DistDir "callrizer-backend")) {
    Remove-Item -Recurse -Force (Join-Path $DistDir "callrizer-backend")
}

# 4. Run PyInstaller
Write-Host "[2/4] Executing PyInstaller build from spec file..." -ForegroundColor Yellow
Push-Location $BackendDir
try {
    & $PyInstaller --noconfirm --clean $SpecFile --distpath $DistDir --workpath $BuildDir
}
finally {
    Pop-Location
}

# 5. Verify output
Write-Host "[3/4] Verifying packaged executable..." -ForegroundColor Yellow
if (-not (Test-Path $TargetExe)) {
    Write-Error "Build failed: $TargetExe was not generated."
    exit 1
}

# 6. Calculate artifact statistics
$TotalFiles = (Get-ChildItem -Recurse -File (Join-Path $DistDir "callrizer-backend")).Count
$FolderSizeMB = [math]::Round(((Get-ChildItem -Recurse -File (Join-Path $DistDir "callrizer-backend") | Measure-Object -Property Length -Sum).Sum / 1MB), 2)

Write-Host "=================================================================" -ForegroundColor Green
Write-Host " [+] Standalone Backend Successfully Packaged!" -ForegroundColor Green
Write-Host " [+] Executable: $TargetExe" -ForegroundColor Green
Write-Host " [+] Total Files: $TotalFiles" -ForegroundColor Green
Write-Host " [+] Package Size: $FolderSizeMB MB" -ForegroundColor Green
Write-Host "=================================================================" -ForegroundColor Green

