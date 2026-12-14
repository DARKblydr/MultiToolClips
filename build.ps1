param(
    [string]$PythonLauncher = "py",
    [string]$PythonVersion = "3.12",
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectRoot

$LauncherCommand = Get-Command $PythonLauncher -ErrorAction SilentlyContinue
if (-not $LauncherCommand) {
    throw "Command '$PythonLauncher' not found. Install Python and the Windows Python Launcher."
}

$BuildVenv = Join-Path $ProjectRoot ".build-venv"
$BuildPython = Join-Path $BuildVenv "Scripts\python.exe"
$DistDirectory = Join-Path $ProjectRoot "dist"
$WorkDirectory = Join-Path $ProjectRoot "build\pyinstaller"

if ($Clean) {
    foreach ($PathToRemove in @($DistDirectory, $WorkDirectory)) {
        if (Test-Path -LiteralPath $PathToRemove) {
            Remove-Item -LiteralPath $PathToRemove -Recurse -Force
        }
    }
}

if (-not (Test-Path -LiteralPath $BuildPython)) {
    if ($PythonLauncher -eq "py") {
        & $PythonLauncher "-$PythonVersion" -m venv $BuildVenv
    } else {
        & $PythonLauncher -m venv $BuildVenv
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create the build virtual environment."
    }
}

$VersionOutput = & $BuildPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0) {
    throw "Could not determine the Python version in build-venv."
}
if ($VersionOutput -ne $PythonVersion) {
    throw "Expected Python $PythonVersion but found $VersionOutput. Remove .build-venv or choose another version with -PythonVersion."
}

& $BuildPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw "Could not update pip in build-venv."
}

& $BuildPython -m pip install -r (Join-Path $ProjectRoot "requirements-build.txt")
if ($LASTEXITCODE -ne 0) {
    throw "Could not install build dependencies."
}

& $BuildPython -m PyInstaller `
    --noconfirm `
    --clean `
    --distpath $DistDirectory `
    --workpath $WorkDirectory `
    (Join-Path $ProjectRoot "YTShortsClipMaker.spec")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed."
}

$Executable = Join-Path $DistDirectory "YTShortsClipMaker.exe"
if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) {
    throw "Build finished without the expected file: $Executable"
}

Write-Host ""
Write-Host "Build ready: $Executable" -ForegroundColor Green
Write-Host "First launch checks dependencies, FFmpeg, and the Whisper model cache."
