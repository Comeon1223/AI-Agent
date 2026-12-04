@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\Activate.ps1" (
    echo [ERROR] Virtual environment not found.
    pause
    exit /b 1
)

powershell -NoExit -NoProfile -ExecutionPolicy Bypass -Command "& '.\.venv\Scripts\Activate.ps1'; Write-Host ''; Write-Host 'RAG_demo environment activated.' -ForegroundColor Green; Write-Host \"Python: $env:VIRTUAL_ENV\"; Write-Host 'Type \"deactivate\" to exit.'"
