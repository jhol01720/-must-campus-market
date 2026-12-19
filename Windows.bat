@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0Project" || goto badpath
if not exist "scripts\start_market.sh" goto badpath
if not exist "SHA256SUMS.txt" goto badpath
where wsl.exe >nul 2>&1
if errorlevel 1 goto nowindows
set "distro=Ubuntu-24.04"
echo Checking Ubuntu. On first launch, choose a username and password when prompted.
wsl.exe -d Ubuntu-24.04 --exec /bin/true
if not errorlevel 1 goto run
wsl.exe -d Ubuntu --exec /bin/test -e /etc/lsb-release
if errorlevel 1 goto setup
wsl.exe -d Ubuntu --exec /bin/grep -q "DISTRIB_RELEASE=24.04" /etc/lsb-release
if errorlevel 1 goto setup
set "distro=Ubuntu"
:run
echo Starting Campus Market. Keep this window open.
wsl.exe -d "%distro%" --cd "%CD%" --exec /bin/bash ./scripts/start_market.sh --windows
set "result=%errorlevel%"
if "%result%"=="0" goto done
echo.
echo Startup stopped. Check the message above. Extract the full ZIP to a local drive and try again.
echo If Ubuntu is new, open it from the Start menu and set up your username and password.
pause
:done
popd
exit /b %result%

:setup
echo Windows needs WSL 2 with Ubuntu 24.04.
echo Setup needs internet access and administrator approval. A restart may be required.
echo If Ubuntu is already installed, open it from the Start menu to finish setup.
choice /c YN /m "Install WSL and Ubuntu 24.04?"
if not "%errorlevel%"=="1" exit /b 1
powershell.exe -NoProfile -Command "try { $p=Start-Process -FilePath (Join-Path $env:WINDIR 'System32\wsl.exe') -ArgumentList '--install','-d','Ubuntu-24.04' -Verb RunAs -Wait -PassThru -ErrorAction Stop; exit $p.ExitCode } catch { Write-Host $_.Exception.Message; exit 1 }"
if errorlevel 1 goto installhelp
echo Restart if prompted. Open Ubuntu 24.04 to set your username and password, then open Windows.bat again.
pause
exit /b 0
:installhelp
echo In an administrator PowerShell window, run wsl --install -d Ubuntu-24.04 and follow the prompts.
pause
exit /b 1
:nowindows
echo Windows could not find wsl.exe. Open Start Here.html and check the Windows installation instructions.
pause
exit /b 1
:badpath
echo Extract the whole ZIP to a local folder. Keep Project next to Windows.bat.
pause
exit /b 1
