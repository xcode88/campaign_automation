@echo off
REM Deploy the latest campaign_automation*.zip from Downloads onto this project.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" deploy_from_downloads.py
) else (
    python deploy_from_downloads.py
)
echo.
pause
