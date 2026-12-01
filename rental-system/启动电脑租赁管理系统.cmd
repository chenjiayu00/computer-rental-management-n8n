@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -c "import flask, mysql.connector, waitress, PIL" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto failed
)
if not exist "instance\mysql.bin" (
    ".venv\Scripts\python.exe" setup_rental.py
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -B rental_workflow_events.py --ensure-running
if errorlevel 1 echo Workflow event API is unavailable. Review instance\workflow-events.log.
".venv\Scripts\python.exe" app.py %*
if errorlevel 1 goto failed
exit /b 0

:failed
echo The rental system could not start. Please review the message above.
pause
exit /b 1
