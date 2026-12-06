@echo off
REM ------------------------------------------------------------------
REM  HAXAGON Control Tower - one-command offline run (Windows)
REM  No cloud account, no Node.js, no build step.
REM ------------------------------------------------------------------
setlocal
cd /d "%~dp0"

if "%PORT%"=="" set PORT=8000
if "%HOST%"=="" set HOST=127.0.0.1

where py >nul 2>nul
if %ERRORLEVEL%==0 (
  set "PYTHON=py -3"
) else (
  where python >nul 2>nul
  if %ERRORLEVEL%==0 (
    set "PYTHON=python"
  ) else (
    echo Python 3.10+ is required. Install it from https://www.python.org/downloads/
    pause
    exit /b 1
  )
)

if not exist ".venv" (
  echo Creating virtual environment...
  %PYTHON% -m venv .venv
)

call .venv\Scripts\activate.bat
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt

if "%HAXAGON_DB_PATH%"=="" set "HAXAGON_DB_PATH=%CD%\data\haxagon.db"

echo.
echo   HAXAGON Control Tower
echo   ---------------------------------------------
echo   URL    : http://%HOST%:%PORT%
echo   Data   : %HAXAGON_DB_PATH%
echo   Engine : offline (no external API)
echo   Stop   : Ctrl+C
echo.

start "" "http://%HOST%:%PORT%"
python -m uvicorn backend.main:app --host %HOST% --port %PORT%

endlocal
