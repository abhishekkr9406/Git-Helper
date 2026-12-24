@echo off
setlocal enabledelayedexpansion
REM GitHelper Production Packaging Build Script (Windows)

if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
) else (
    set "PY_EXE=python"
)

"%PY_EXE%" -c "import sys; sys.path.insert(0, 'src'); from githelper import __version__; print(__version__)" > "%TEMP%\gh_ver.txt"
set /p APP_VERSION=<"%TEMP%\gh_ver.txt"
del /q "%TEMP%\gh_ver.txt" >nul 2>&1
if not defined APP_VERSION (
    echo [ERROR] Could not resolve GitHelper version from src\githelper\__init__.py.
    exit /b 1
)

echo ===================================================
echo Building GitHelper v%APP_VERSION% (Windows)
echo ===================================================

if exist "dist\GitHelper" rmdir /s /q "dist\GitHelper" >nul 2>&1
if exist "dist\installer\GitHelper-Setup-v*.exe" del /q "dist\installer\GitHelper-Setup-v*.exe" >nul 2>&1
if exist "dist\GitHelper-Portable-v*-win64.zip" del /q "dist\GitHelper-Portable-v*-win64.zip" >nul 2>&1
if exist "dist\SHA256SUMS.txt" del /q "dist\SHA256SUMS.txt" >nul 2>&1

"%PY_EXE%" -m PyInstaller --clean --noconfirm GitHelper.spec
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed with exit code !ERRORLEVEL!.
    exit /b !ERRORLEVEL!
)

echo Standalone executable built: dist\GitHelper.exe

set "PF86=%ProgramFiles(x86)%"
set "PF64=%ProgramFiles%"
set "ISCC_EXE="

where iscc.exe >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%i in ('where iscc.exe') do set "ISCC_EXE=%%i"
)
if not defined ISCC_EXE (
    if exist "%PF86%\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%PF86%\Inno Setup 6\ISCC.exe"
)
if not defined ISCC_EXE (
    if exist "%PF64%\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%PF64%\Inno Setup 6\ISCC.exe"
)
if not defined ISCC_EXE (
    if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
)

if defined ISCC_EXE (
    echo Building Windows Installer via "!ISCC_EXE!"...
    "!ISCC_EXE!" "/DAppVersion=%APP_VERSION%" installer\GitHelper.iss
    if errorlevel 1 (
        echo [ERROR] Inno Setup compilation failed with exit code !ERRORLEVEL!.
        exit /b !ERRORLEVEL!
    )
    echo Installer built: dist\installer\GitHelper-Setup-v%APP_VERSION%.exe
) else (
    echo [WARN] Inno Setup ISCC.exe not found; skipping installer build.
)

powershell -NoProfile -Command "$zipDir = 'dist\portable_stage'; Remove-Item -Recurse -Force $zipDir -ErrorAction SilentlyContinue; New-Item -ItemType Directory -Path $zipDir | Out-Null; Copy-Item 'dist\GitHelper.exe','README.md','LICENSE','SECURITY.md' -Destination $zipDir -ErrorAction SilentlyContinue; $zipOut = 'dist\GitHelper-Portable-v%APP_VERSION%-win64.zip'; Remove-Item -Force $zipOut -ErrorAction SilentlyContinue; Compress-Archive -Path (Join-Path $zipDir '*') -DestinationPath $zipOut; Remove-Item -Recurse -Force $zipDir"
echo Portable archive built: dist\GitHelper-Portable-v%APP_VERSION%-win64.zip

powershell -NoProfile -Command "$files = @('dist\GitHelper.exe') + (Get-ChildItem 'dist\installer\*.exe','dist\GitHelper-Portable-*.zip' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }); $out = foreach ($f in $files) { if (Test-Path $f) { $h = (Get-FileHash $f -Algorithm SHA256).Hash.ToLower(); \"$h  $(Split-Path $f -Leaf)\" } }; $out | Out-File -FilePath 'dist\SHA256SUMS.txt' -Encoding utf8"
echo Checksums written to dist\SHA256SUMS.txt
echo Build completed successfully.
