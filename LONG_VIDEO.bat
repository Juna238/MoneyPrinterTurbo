@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
echo Lambi video (16:9, lagbhag 7 minute, YouTube) bana raha hoon...
".venv\Scripts\python.exe" auto.py --long
if /i not "%~1"=="scheduled" pause
