@echo off
setlocal
cd /d "%~dp0.."
if errorlevel 1 exit /b 1
set "PYTHONUTF8=1"
if defined VSCMD_VER goto :ready
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" goto :missing
for /f "usebackq tokens=*" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%i"
if not defined VSROOT goto :missing
call "%VSROOT%\Common7\Tools\VsDevCmd.bat" -no_logo -arch=x64 -host_arch=x64
if errorlevel 1 exit /b 1
:ready
if not exist ".local-build\venv\Scripts\python.exe" (
    python -m venv .local-build\venv
    if errorlevel 1 exit /b 1
)
set "PY=.local-build\venv\Scripts\python.exe"
"%PY%" -m pip install -r requirements-nx721j.txt
if errorlevel 1 exit /b 1
"%PY%" -B scripts\build-nx721j.py --test
exit /b %errorlevel%
:missing
echo Install Visual Studio Build Tools with the Desktop development with C++ workload.
exit /b 1
