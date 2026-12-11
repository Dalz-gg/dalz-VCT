@echo off
rem DALZ GAMES BOT: double-click to update to the latest version from GitHub (Windows)
cd /d "%~dp0"
set PYTHONUTF8=1

git pull || goto :error
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :error
)
echo.
echo [done] Updated. Close the bot window and run start.bat again.
pause
exit /b 0

:error
echo [error] Update failed. See the messages above.
pause
exit /b 1
