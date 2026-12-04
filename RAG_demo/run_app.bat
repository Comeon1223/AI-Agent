@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found.
    echo Run: python -m venv .venv
    echo      .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

echo Starting RAG client at http://127.0.0.1:7860 ...
echo Press Ctrl+C to stop.
echo.
".venv\Scripts\python.exe" app.py

echo.
pause
