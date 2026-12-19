@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo  Folder: %CD%
if not exist "panel.py" (
  echo  GALAT FOLDER: yahan panel.py nahi hai. Ye UPDATE.bat MoneyPrinterTurbo-auto-upload folder mein rakho.
  pause
  exit /b 1
)
echo  Nayi files download ho rahi hain, thoda ruko...
set BASE=https://raw.githubusercontent.com/Juna238/MoneyPrinterTurbo/auto-upload
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; try { foreach($f in 'auto.py','panel.py','app/services/upload_post.py'){ Invoke-WebRequest -UseBasicParsing -Uri ($env:BASE+'/'+$f) -OutFile ($f+'.new') }; foreach($f in 'auto.py','panel.py','app/services/upload_post.py'){ Move-Item -Force ($f+'.new') $f }; Write-Host 'OK' } catch { Write-Host ('FAIL: '+$_.Exception.Message); exit 1 }"
if errorlevel 1 (
  echo.
  echo  Download fail hua. Internet check karo aur dobara double-click karo. Purani files safe hain.
  pause
  exit /b 1
)
echo.
echo  UPDATE HO GAYA. Ab APP.bat dobara kholo.
pause
