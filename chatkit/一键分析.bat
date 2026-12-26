@echo off
chcp 65001 >nul
setlocal EnableExtensions
set "KIT=%~dp0"
set "PY=python"
if defined CHATKIT_PYTHON set "PY=%CHATKIT_PYTHON%"
where "%PY%" >nul 2>nul
if errorlevel 1 (
  echo Python not found. Install Python 3.9+ and check "Add Python to PATH".
  pause
  exit /b 1
)
set "INPUT=%~1"
if "%INPUT%"=="" (
  echo Drag and drop your chat export file onto this .bat, or type its path:
  set /p "INPUT=File path: "
)
set "INPUT=%INPUT:"=%"
if not exist "%INPUT%" (
  echo File not found: %INPUT%
  pause
  exit /b 1
)
set "STAMP="
for /f "delims=" %%T in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%T"
if not defined STAMP set "STAMP=%DATE:~0,4%%DATE:~5,2%%DATE:~8,2%_%TIME:~0,2%%TIME:~3,2%"
set "STAMP=%STAMP: =0%"
set "OUT=%KIT%out\run_%STAMP%"
"%PY%" "%KIT%chatkit.py" run --profile quick --in "%INPUT%" --out "%OUT%"
if errorlevel 1 (
  echo Analysis failed. See the messages above.
  pause
  exit /b 1
)
if not defined CHATKIT_NO_OPEN start "" "%OUT%\report_quick.html"
echo Report opened: %OUT%\report_quick.html
if not defined CHATKIT_NO_PAUSE pause
