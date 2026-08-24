@echo off
REM GitHelper Standalone Packaging Build Script
echo ===================================================
echo Building GitHelper Standalone Executable (Windows)
echo ===================================================

pyinstaller --clean --noconfirm GitHelper.spec

if %ERRORLEVEL% EQU 0 (
    echo.
    echo ===================================================
    echo Build Succeeded!
    echo Output directory: dist\GitHelper\
    echo Executable: dist\GitHelper\GitHelper.exe
    echo ===================================================
) else (
    echo.
    echo [ERROR] PyInstaller build failed with error code %ERRORLEVEL%.
)
