@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" serve.py --open
if errorlevel 1 pause
