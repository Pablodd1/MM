@echo off
setlocal
rem Decision Desk demo launcher. Double-click this file.
rem   demo.cmd          -> the Money Mark tenant (the material on this machine)
rem   demo.cmd acme     -> another tenant id
rem It checks the demo is ready before anyone sees it, starts the app if it is not running,
rem and opens the browser once the app answers. Leave the window open: closing it stops the demo.
cd /d "%~dp0"
set "TENANT=mm"
if not "%~1"=="" set "TENANT=%~1"
set "MMDESK_DATA_DIR=%cd%\data"
title Decision Desk demo
echo.
echo Decision Desk demo  -  tenant %TENANT%
echo.

powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 http://127.0.0.1:8791/health; exit 0 } catch { exit 1 }"
if not errorlevel 1 goto running

echo [1/2] Checking the material is ready...
".venv\Scripts\python.exe" scripts\preflight.py --tenant %TENANT%
if errorlevel 1 goto notready
echo.
goto startserver

:startserver
echo [2/2] Starting the app. Leave this window open; closing it stops the demo.
if not defined DEMO_NO_OPEN start "Decision Desk browser" /min ".venv\Scripts\python.exe" scripts\open_when_ready.py "http://127.0.0.1:8791/?tenant=%TENANT%"
".venv\Scripts\python.exe" -m uvicorn mmdesk.service:app --host 127.0.0.1 --port 8791 --log-level warning
if errorlevel 1 echo The app stopped with an error - read the lines above.
echo.
echo The demo app has stopped. This window can now be closed.
pause
goto :eof

:running
echo The app is already running. Checking that it is ready...
".venv\Scripts\python.exe" scripts\preflight.py --tenant %TENANT% --url http://127.0.0.1:8791
if errorlevel 1 goto notready
if not defined DEMO_NO_OPEN start "" "http://127.0.0.1:8791/?tenant=%TENANT%"
goto :eof

:notready
echo.
echo Fix what is marked FAIL above, then run this again.
choice /C YN /M "Start anyway, ignoring the failed checks (last resort: no internet for the market-data check)"
if errorlevel 2 exit /b 1
echo Starting without the failed checks. Anything that needs missing data will say so honestly on the card.
goto startserver
