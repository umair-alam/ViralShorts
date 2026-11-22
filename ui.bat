@echo off
cd /d "%~dp0"
if not exist .venv (echo Run setup.bat first. & pause & exit /b 1)
title ViralShorts app
echo Starting the ViralShorts app in your browser...
echo Keep this window open while you use it. Close it to stop the app.
.venv\Scripts\python.exe ui\server.py
pause
