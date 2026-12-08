@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0\.."
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" scripts\start_finsight.py %*
) else (
  where py >nul 2>nul
  if errorlevel 1 (
    python scripts\start_finsight.py %*
  ) else (
    py -3 scripts\start_finsight.py %*
  )
)
if errorlevel 1 pause
endlocal
