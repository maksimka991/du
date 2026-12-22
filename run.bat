@echo off
chcp 65001 >nul
echo ========================================================
echo   Deutsch im Kontext - Навчальний сервер (FastAPI)
echo   Очікуємо старт сервера і відкриваємо http://127.0.0.1:8000
echo ========================================================
start "" /b powershell -NoProfile -Command "for ($i=0; $i -lt 30; $i++) { try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 1; if ($r.StatusCode -eq 200) { Start-Process 'http://127.0.0.1:8000'; break } } catch {}; Start-Sleep -Milliseconds 500 }"
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --reload
