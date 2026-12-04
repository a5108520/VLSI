@echo off
rem Double-click to install SoC Builder for this Windows user (no admin rights needed).
rem It creates a Python environment, installs SoC Builder with VHDL support, puts a "SoC Builder" icon on the desktop and in
rem the Start menu, and prepares a demo design in %USERPROFILE%\SoCBuilder-demo. Running it again updates the installation.
rem (A "UNC paths are not supported" line above, when started from a network folder, is harmless.)
setlocal
cd /d "%USERPROFILE%"
echo.
echo   Installing SoC Builder - this takes 2-3 minutes the first time ...
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_windows.ps1" -Demo "%USERPROFILE%\SoCBuilder-demo" %*
if errorlevel 1 (
    echo.
    echo   The installation did not finish - read the message above.
) else (
    echo.
    echo   Ready: double-click "SoC Builder" on your desktop.
)
echo.
pause
