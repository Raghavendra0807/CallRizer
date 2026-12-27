# ==============================================================================
# Callrizer Windows Release Build & Installer Generation Script
# Version: 0.8.3
# ==============================================================================

[CmdletBinding()]
param (
    [switch]$SkipBackendBuild,
    [switch]$SkipFrontendBuild,
    [string]$Version = "0.8.3"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$ScriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptRoot

Write-Host "=================================================================" -ForegroundColor Cyan
Write-Host " CALLRIZER WINDOWS RELEASE & INSTALLER BUILD PIPELINE v$Version" -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor Cyan

# ------------------------------------------------------------------------------
# Stage 1: Toolchain Validation
# ------------------------------------------------------------------------------
Write-Host "`n[1/6] Validating Build Toolchain..." -ForegroundColor Yellow

$Tools = @{
    Python = $null
    Node   = $null
    Npm    = $null
    Cargo  = $null
    NSIS   = $null
}

# 1. Python check
if (Test-Path "$ScriptRoot\backend\.venv\Scripts\python.exe") {
    $Tools.Python = "$ScriptRoot\backend\.venv\Scripts\python.exe"
} else {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) { $Tools.Python = $pyCmd.Source }
}

if (-not $Tools.Python) {
    Write-Error "ERROR: Python 3.11 was not found in PATH or in backend\.venv!"
    exit 1
}
Write-Host "  [+] Python: $($Tools.Python)" -ForegroundColor Green

# 2. Node & npm check
$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if ($nodeCmd) { $Tools.Node = $nodeCmd.Source } else {
    Write-Error "ERROR: Node.js is required but was not found in PATH!"
    exit 1
}
Write-Host "  [+] Node.js: $($Tools.Node)" -ForegroundColor Green

$npmCmd = Get-Command npm -ErrorAction SilentlyContinue
if ($npmCmd) { $Tools.Npm = $npmCmd.Source } else {
    Write-Error "ERROR: npm is required but was not found in PATH!"
    exit 1
}
Write-Host "  [+] npm: $($Tools.Npm)" -ForegroundColor Green

# 3. Cargo / Rust check
$cargoCmd = Get-Command cargo -ErrorAction SilentlyContinue
if ($cargoCmd) {
    $Tools.Cargo = $cargoCmd.Source
    Write-Host "  [+] Cargo (Rust): $($Tools.Cargo)" -ForegroundColor Green
} else {
    Write-Host "  [i] Cargo (Rust) is not on PATH. (Required for compiling native Tauri Rust binary)" -ForegroundColor DarkYellow
}

# 4. NSIS (makensis) check
$nsisCmd = Get-Command makensis -ErrorAction SilentlyContinue
if ($nsisCmd) {
    $Tools.NSIS = $nsisCmd.Source
    Write-Host "  [+] NSIS Compiler: $($Tools.NSIS)" -ForegroundColor Green
} else {
    Write-Host "  [i] makensis is not on PATH." -ForegroundColor DarkYellow
}

# ------------------------------------------------------------------------------
# Stage 2: Build Packaged Python Backend
# ------------------------------------------------------------------------------
Write-Host "`n[2/6] Building Standalone PyInstaller Backend..." -ForegroundColor Yellow

$BackendDistDir = "$ScriptRoot\backend\dist\callrizer-backend"
$BackendExe = "$BackendDistDir\callrizer-backend.exe"

if ($SkipBackendBuild -and (Test-Path $BackendExe)) {
    Write-Host "  [*] Skipping backend build (reusing existing: $BackendExe)" -ForegroundColor Cyan
} else {
    & "$ScriptRoot\package_backend.ps1"
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $BackendExe)) {
        Write-Error "ERROR: Backend packaging failed!"
        exit 1
    }
}

$BackendSizeMB = [math]::Round(((Get-ChildItem -Path $BackendDistDir -Recurse | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
Write-Host "  [+] Backend binary verified: $BackendExe ($BackendSizeMB MB)" -ForegroundColor Green

# ------------------------------------------------------------------------------
# Stage 3: Build React Frontend
# ------------------------------------------------------------------------------
Write-Host "`n[3/6] Building React Frontend..." -ForegroundColor Yellow

$FrontendDist = "$ScriptRoot\frontend\dist\index.html"
if ($SkipFrontendBuild -and (Test-Path $FrontendDist)) {
    Write-Host "  [*] Skipping frontend build (reusing existing: $FrontendDist)" -ForegroundColor Cyan
} else {
    Push-Location "$ScriptRoot\frontend"
    try {
        & npm run build
        if ($LASTEXITCODE -ne 0) {
            Write-Error "ERROR: Frontend compilation failed!"
            exit 1
        }
    } finally {
        Pop-Location
    }
}

if (-not (Test-Path $FrontendDist)) {
    Write-Error "ERROR: Frontend dist/index.html not found!"
    exit 1
}
Write-Host "  [+] Frontend built successfully: $FrontendDist" -ForegroundColor Green

# ------------------------------------------------------------------------------
# Stage 4: Production Resource Staging
# ------------------------------------------------------------------------------
Write-Host "`n[4/6] Staging Production Release Layout..." -ForegroundColor Yellow

$ReleaseStagingDir = "$ScriptRoot\dist\release\Callrizer-v$Version"
if (Test-Path $ReleaseStagingDir) {
    Remove-Item -Path $ReleaseStagingDir -Recurse -Force
}
New-Item -ItemType Directory -Path "$ReleaseStagingDir\resources\callrizer-backend" -Force | Out-Null
New-Item -ItemType Directory -Path "$ReleaseStagingDir\app" -Force | Out-Null
New-Item -ItemType Directory -Path "$ReleaseStagingDir\icons" -Force | Out-Null

# Copy backend
Copy-Item -Path "$BackendDistDir\*" -Destination "$ReleaseStagingDir\resources\callrizer-backend" -Recurse -Force

# Copy frontend
Copy-Item -Path "$ScriptRoot\frontend\dist\*" -Destination "$ReleaseStagingDir\app" -Recurse -Force

# Copy the Chrome companion for the portable release.
Copy-Item -LiteralPath "$ScriptRoot\browser-extension" -Destination "$ReleaseStagingDir\browser-extension" -Recurse -Force

# Copy icons
Copy-Item -Path "$ScriptRoot\frontend\src-tauri\icons\*" -Destination "$ReleaseStagingDir\icons" -Recurse -Force

# Copy Tauri binary if compiled
$TauriExe = "$ScriptRoot\frontend\src-tauri\target\release\callrizer.exe"
if (Test-Path $TauriExe) {
    Copy-Item -Path $TauriExe -Destination "$ReleaseStagingDir\Callrizer.exe" -Force
    Write-Host "  [+] Bundled Tauri native binary: $ReleaseStagingDir\Callrizer.exe" -ForegroundColor Green
}

# Create production launcher batch / script
$LauncherBatContent = @"
@echo off
set "CALLRIZER_ENV=production"
if exist "%~dp0Callrizer.exe" (
    start "" "%~dp0Callrizer.exe"
    exit /b 0
)
start "" "%~dp0resources\callrizer-backend\callrizer-backend.exe"
start "" "%~dp0app\index.html"
exit /b 0
"@
Set-Content -Path "$ReleaseStagingDir\Callrizer.bat" -Value $LauncherBatContent -Encoding ASCII

# Create silent launcher VBScript
$LauncherVbsContent = @"
Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
WshShell.Run "Callrizer.bat", 0, False
"@
Set-Content -Path "$ReleaseStagingDir\Callrizer.vbs" -Value $LauncherVbsContent -Encoding ASCII

Write-Host "  [+] Production files staged to: $ReleaseStagingDir" -ForegroundColor Green

# ------------------------------------------------------------------------------
# Stage 5: Installer Generation
# ------------------------------------------------------------------------------
Write-Host "`n[5/6] Generating Windows Installer..." -ForegroundColor Yellow

$InstallerOutputDir = "$ScriptRoot\dist\installer"
New-Item -ItemType Directory -Path $InstallerOutputDir -Force | Out-Null
$InstallerOutputExe = "$InstallerOutputDir\Callrizer-Setup-$Version.exe"

if ($Tools.Cargo) {
    Write-Host "  [*] Invoking Tauri CLI bundler..." -ForegroundColor Cyan
    Push-Location "$ScriptRoot\frontend"
    try {
        & npm run tauri build -- --bundles nsis
        if ($LASTEXITCODE -eq 0) {
            $tauriInstaller = Get-Item -LiteralPath "$ScriptRoot\frontend\src-tauri\target\release\bundle\nsis\Callrizer_${Version}_x64-setup.exe" -ErrorAction SilentlyContinue
            if ($tauriInstaller) {
                Copy-Item -Path $tauriInstaller.FullName -Destination $InstallerOutputExe -Force
                Write-Host "  [+] Native Tauri NSIS Installer created: $InstallerOutputExe" -ForegroundColor Green
            }
        }
    } finally {
        Pop-Location
    }
}

if (-not (Test-Path $InstallerOutputExe) -and $Tools.NSIS) {
    Write-Host "  [*] Compiling NSIS script with makensis..." -ForegroundColor Cyan
    & $Tools.NSIS "$ScriptRoot\frontend\src-tauri\installer.nsi"
}

# Create portable standalone self-extracting setup script for standalone distribution
$SetupPs1Path = "$InstallerOutputDir\Install-Callrizer.ps1"
$SetupScript = @"
# ==============================================================================
# Callrizer Windows Automated Installer
# Version: $Version
# ==============================================================================
[CmdletBinding()]
param (
    [string]`$InstallDir = "`$env:LOCALAPPDATA\Programs\Callrizer",
    [switch]`$NoDesktopShortcut,
    [switch]`$NoStartMenuShortcut
)

`$ErrorActionPreference = "Stop"
Write-Host "Installing Callrizer v$Version to `$InstallDir..." -ForegroundColor Cyan

# 1. Create target directory
if (Test-Path `$InstallDir) {
    Write-Host "Removing previous installation from `$InstallDir..." -ForegroundColor Yellow
    Get-Process -Name "callrizer-backend" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Remove-Item -Path `$InstallDir -Recurse -Force
}
New-Item -ItemType Directory -Path `$InstallDir -Force | Out-Null

# 2. Copy application payload
`$SourceDir = Split-Path -Parent `$MyInvocation.MyCommand.Path
`$PayloadDir = Join-Path (Split-Path -Parent `$SourceDir) "release\Callrizer-v$Version"

if (-not (Test-Path `$PayloadDir)) {
    `$PayloadDir = Join-Path `$SourceDir "Callrizer-v$Version"
}

if (Test-Path `$PayloadDir) {
    Copy-Item -Path "`$PayloadDir\*" -Destination `$InstallDir -Recurse -Force
} else {
    Write-Error "Payload directory not found: `$PayloadDir"
    exit 1
}

`$WshShell = New-Object -ComObject WScript.Shell
`$StartMenuDir = "`$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Callrizer"

# 3. Create Start Menu Shortcut
if (-not `$NoStartMenuShortcut) {
    try {
        New-Item -ItemType Directory -Path `$StartMenuDir -Force | Out-Null
        `$Shortcut = `$WshShell.CreateShortcut("`$StartMenuDir\Callrizer.lnk")
        if (Test-Path "`$InstallDir\Callrizer.exe") {
            `$Shortcut.TargetPath = "`$InstallDir\Callrizer.exe"
        } elseif (Test-Path "`$InstallDir\Callrizer.vbs") {
            `$Shortcut.TargetPath = "wscript.exe"
            `$Shortcut.Arguments = '`"' + `$InstallDir + '\Callrizer.vbs`"'
        } else {
            `$Shortcut.TargetPath = "`$InstallDir\Callrizer.bat"
        }
        `$Shortcut.WorkingDirectory = `$InstallDir
        `$Shortcut.IconLocation = "`$InstallDir\icons\icon.ico"
        `$Shortcut.Description = "Callrizer - AI Conversation Assistant"
        `$Shortcut.Save()
        Write-Host "  [+] Start Menu shortcut created: `$StartMenuDir\Callrizer.lnk" -ForegroundColor Green
    } catch {
        Write-Warning "Start Menu shortcut creation could not be completed: `$_"
    }
}

# 4. Create Desktop Shortcut
if (-not `$NoDesktopShortcut) {
    try {
        `$DesktopShortcut = `$WshShell.CreateShortcut("`$env:USERPROFILE\Desktop\Callrizer.lnk")
        if (Test-Path "`$InstallDir\Callrizer.exe") {
            `$DesktopShortcut.TargetPath = "`$InstallDir\Callrizer.exe"
        } elseif (Test-Path "`$InstallDir\Callrizer.vbs") {
            `$DesktopShortcut.TargetPath = "wscript.exe"
            `$DesktopShortcut.Arguments = '`"' + `$InstallDir + '\Callrizer.vbs`"'
        } else {
            `$DesktopShortcut.TargetPath = "`$InstallDir\Callrizer.bat"
        }
        `$DesktopShortcut.WorkingDirectory = `$InstallDir
        `$DesktopShortcut.IconLocation = "`$InstallDir\icons\icon.ico"
        `$DesktopShortcut.Description = "Callrizer - AI Conversation Assistant"
        `$DesktopShortcut.Save()
        Write-Host "  [+] Desktop shortcut created: `$env:USERPROFILE\Desktop\Callrizer.lnk" -ForegroundColor Green
    } catch {
        Write-Warning "Desktop shortcut creation could not be completed: `$_"
    }
}

# 5. Create Uninstaller script
`$UninstallerPath = "`$InstallDir\Uninstall.ps1"
`$UninstallerContent = @'
[CmdletBinding()]
param (
    [switch]`$PurgeData
)
Write-Host "Uninstalling Callrizer..." -ForegroundColor Yellow
`$TargetInstallDir = `$PSScriptRoot

# Terminate running backend processes
Get-Process -Name "callrizer-backend" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

# Remove shortcuts
Remove-Item -Path "`$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Callrizer" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -Path "`$env:USERPROFILE\Desktop\Callrizer.lnk" -Force -ErrorAction SilentlyContinue

# Preserve or purge user data
if (`$PurgeData) {
    Write-Host "Purging models and logs at `$env:LOCALAPPDATA\Callrizer..." -ForegroundColor Yellow
    Remove-Item -Path "`$env:LOCALAPPDATA\Callrizer" -Recurse -Force -ErrorAction SilentlyContinue
} else {
    Write-Host "Preserved user models and logs at `$env:LOCALAPPDATA\Callrizer (pass -PurgeData to remove)." -ForegroundColor Cyan
}

# Remove installed application binaries except active uninstaller
Get-ChildItem -Path `$TargetInstallDir -Exclude "Uninstall.ps1" | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

# Remove remaining folder via brief background job
Start-Process -WindowStyle Hidden -FilePath "powershell.exe" -ArgumentList @("-NoProfile", "-Command", "Start-Sleep -Seconds 2; Remove-Item -LiteralPath '`$TargetInstallDir' -Recurse -Force -ErrorAction SilentlyContinue")
Write-Host "Callrizer uninstalled successfully." -ForegroundColor Green
'@
Set-Content -Path `$UninstallerPath -Value `$UninstallerContent -Encoding UTF8

# 6. Create uninstaller shortcut
if (-not `$NoStartMenuShortcut) {
    try {
        `$UninstShortcut = `$WshShell.CreateShortcut("`$StartMenuDir\Uninstall Callrizer.lnk")
        `$UninstShortcut.TargetPath = "powershell.exe"
        `$UninstShortcut.Arguments = '-ExecutionPolicy Bypass -File "' + `$UninstallerPath + '"'
        `$UninstShortcut.WorkingDirectory = `$InstallDir
        `$UninstShortcut.IconLocation = "`$InstallDir\icons\icon.ico"
        `$UninstShortcut.Save()
    } catch {
        Write-Warning "Uninstaller shortcut creation could not be completed: `$_"
    }
}

Write-Host "Callrizer v$Version installed successfully!" -ForegroundColor Green
Write-Host "Start Menu Shortcut: `$StartMenuDir\Callrizer.lnk"
Write-Host "Run Callrizer from Desktop or Start Menu."
"@
Set-Content -Path $SetupPs1Path -Value $SetupScript -Encoding UTF8

# Package zip distribution for portable Windows installation
$ZipArchive = "$InstallerOutputDir\Callrizer-Windows-v$Version.zip"
if (Test-Path $ZipArchive) { Remove-Item -Path $ZipArchive -Force }
Compress-Archive -Path "$ReleaseStagingDir\*" -DestinationPath $ZipArchive -CompressionLevel Optimal

Write-Host "  [+] Portable Release Archive: $ZipArchive" -ForegroundColor Green
Write-Host "  [+] Automated Setup Script:   $SetupPs1Path" -ForegroundColor Green

# ------------------------------------------------------------------------------
# Stage 6: Build Summary & Verification
# ------------------------------------------------------------------------------
Write-Host "`n=================================================================" -ForegroundColor Cyan
Write-Host " CALLRIZER RELEASE BUILD SUMMARY" -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor Cyan
Write-Host " [+] Application:      Callrizer" -ForegroundColor White
Write-Host " [+] Release Version:  $Version" -ForegroundColor White
Write-Host " [+] Target OS:        Windows 10 / 11 (x86_64)" -ForegroundColor White
Write-Host " [+] Staged Package:   $ReleaseStagingDir" -ForegroundColor White
Write-Host " [+] Archive Output:   $ZipArchive" -ForegroundColor White
Write-Host " [+] Setup Script:     $SetupPs1Path" -ForegroundColor White
if (Test-Path $InstallerOutputExe) {
    Write-Host " [+] Setup EXE:        $InstallerOutputExe" -ForegroundColor White
}
Write-Host "=================================================================" -ForegroundColor Cyan
Write-Host "SUCCESS: Windows release build generated successfully!`n" -ForegroundColor Green
