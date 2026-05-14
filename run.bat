@echo off
echo Starting CodeMorphX...

:: Move to the folder where this .bat file exists
cd /d "%~dp0"

:: Start backend (FastAPI with Uvicorn)
start cmd /k "cd src && python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000"

:: Start frontend (Vite dev server)
start cmd /k "cd src\frontend && npm run dev"

echo Both frontend and backend are running!
pause