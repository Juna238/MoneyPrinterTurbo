@echo off
cd /d "%~dp0"
where uv >nul 2>nul || powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
uv sync --frozen || goto fail
".venv\Scripts\python.exe" auto.py --setup || goto fail
echo Setup ho gaya. Ab RUN.bat chalao.
pause
exit /b 0
:fail
echo Setup fail hua. Upar wale error ka screenshot bhejo.
pause
exit /b 1
