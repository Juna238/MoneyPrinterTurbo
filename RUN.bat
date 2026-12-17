@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" auto.py
if /i not "%~1"=="scheduled" pause
