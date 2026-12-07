@echo off
setlocal
cd /d "%~dp0backend"

if exist ".venv\Scripts\uvicorn.exe" (
    set "UVICORN_CMD=.venv\Scripts\uvicorn.exe"
) else (
    set "UVICORN_CMD=uvicorn"
)

echo Starting FinSight FastAPI backend on 0.0.0.0:8000...
start "FinSight FastAPI" cmd /k "%UVICORN_CMD% app.main:app --host 0.0.0.0 --port 8000"

echo Starting Cloudflare HTTPS tunnel to http://localhost:8000...
echo Watch below for your https://*.trycloudflare.com URL:
npx --yes cloudflared tunnel --url http://localhost:8000
