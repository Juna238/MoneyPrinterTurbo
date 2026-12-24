@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
echo.
echo  Folder: %CD%
if not exist "panel.py" (
  echo  GALAT FOLDER: yahan panel.py nahi hai. Ye UPDATE.bat MoneyPrinterTurbo-auto-upload folder mein rakho.
  pause
  exit /b 1
)
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else if exist "%USERPROFILE%\.local\bin\uv.exe" (set "PY=%USERPROFILE%\.local\bin\uv.exe run python") else (echo  .venv nahi mila. Pehle SETUP.bat chalao. & pause & exit /b 1)
echo  Nayi files download ho rahi hain, thoda ruko...
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; try { Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/Juna238/MoneyPrinterTurbo/auto-upload/panel.py' -OutFile 'panel_new.py' } catch { Write-Host ('FAIL: '+$_.Exception.Message); exit 1 }"
if errorlevel 1 goto fail
%PY% -c "import sys, panel_new as p; r = p.self_update(skip=('UPDATE.bat',)); print('OK, badli hui files:', len(r['changed'])) if r['ok'] else print('FAIL:', r['error']); sys.exit(0 if r['ok'] else 1)"
if errorlevel 1 goto fail
del panel_new.py >nul 2>&1
echo.
echo  UPDATE HO GAYA. Panel khula ho to band karo, phir APP.bat dobara kholo.
pause
exit /b 0

:fail
del panel_new.py >nul 2>&1
echo.
echo  Update fail hua. Internet check karo aur dobara double-click karo. Purani files safe hain.
pause
exit /b 1
