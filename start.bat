@echo off
setlocal

if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Python environment missing. Complete the Windows setup in README.md first.
    pause
    exit /b 1
)
if not exist "%~dp0backend\.env" (
    echo backend\.env is missing. Complete the Windows setup in README.md first.
    pause
    exit /b 1
)
if not exist "%~dp0frontend\node_modules\vite\bin\vite.js" (
    echo Frontend dependencies missing. Run npm install in the frontend folder first.
    pause
    exit /b 1
)
where npm.cmd >nul 2>&1
if errorlevel 1 (
    echo npm was not found. Install Node.js and reopen this launcher.
    pause
    exit /b 1
)

start "Classroom Backend" /D "%~dp0backend" cmd.exe /d /k "..\.venv\Scripts\python.exe run.py"
start "Classroom Frontend" /D "%~dp0frontend" cmd.exe /d /k "npm.cmd run dev"

echo Frontend and backend launched in separate windows.
echo Open http://127.0.0.1:5000 once the frontend is ready.
echo Press Ctrl+C in each server window to stop it.
endlocal
