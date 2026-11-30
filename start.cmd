@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH="
"C:\Users\coolf\AppData\Local\hermes\hermes-agent\venv\Scripts\python.exe" server.py --port 8766 --data-dir ".runtime"
endlocal
