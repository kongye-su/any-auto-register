@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || exit /b 1
    .venv\Scripts\python.exe -m pip install -r requirements.txt || exit /b 1
)

if exist ".env" (
    for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do if not "%%~B"=="" set "%%A=%%~B"
)

if not defined HOST set "HOST=0.0.0.0"
if not defined PORT set "PORT=8000"

.venv\Scripts\python.exe -m uvicorn main:app --host %HOST% --port %PORT% %*
