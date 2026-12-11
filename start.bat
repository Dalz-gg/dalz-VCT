@echo off
rem DALZ GAMES BOT: double-click to start (Windows)
rem First run creates .venv and installs packages. If the bot stops, it restarts after 10 seconds.
cd /d "%~dp0"
set PYTHONUTF8=1

if not exist ".env" (
  echo [error] .env not found. Copy .env.example to .env and set DISCORD_TOKEN.
  goto :error
)

if not exist ".venv\Scripts\python.exe" (
  echo [setup] Creating .venv ...
  py -m venv .venv || goto :error
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :error
)

:loop
echo [start] %date% %time%
".venv\Scripts\python.exe" main.py
echo [stopped] Restarting in 10 seconds. Close this window to stop the bot.
timeout /t 10 /nobreak >nul
goto loop

:error
pause
exit /b 1
