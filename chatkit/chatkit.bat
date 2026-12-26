@echo off
rem ============================================================
rem  chatkit - one-click entry (ASCII only, safe on any codepage)
rem ============================================================
chcp 65001 >nul
pushd "%~dp0"
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

if defined CHATKIT_PYTHON (
  set "PY=%CHATKIT_PYTHON%"
) else (
  set "PY=python"
)

"%PY%" chatkit.py %*
if errorlevel 1 (
  echo.
  echo [!] Failed. Run "python chatkit.py doctor" to check environment.
)

endlocal
popd
if "%~1"=="" pause
