@echo off
schtasks /create /tn "CGIconicAuto" /tr "\"%~dp0RUN.bat\" scheduled" /sc daily /st 18:00 /f
pause
