@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=%~dp0bin;%PATH%"
echo ========================================================
echo   TikTok Affiliate Zero-Touch - Local Windows Runner
echo   Web Dashboard: http://127.0.0.1:7860
echo   (Nhan Ctrl+C hoac dong cua so de tat bot)
echo ========================================================
"%~dp0.venv\Scripts\python.exe" -m app.main
if errorlevel 1 (
    echo.
    echo [LOI] Chuong trinh da dung. Kiem tra thong bao o tren.
    pause
)

