@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
echo Folder: %CD%
if not exist "panel.py" (echo panel.py is folder mein nahi hai. Ye APP.bat wahi rakho jahan RUN.bat hai. & pause & exit /b 1)
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else if exist "%USERPROFILE%\.local\bin\uv.exe" (set "PY=%USERPROFILE%\.local\bin\uv.exe run python") else (echo .venv nahi mila. Pehle SETUP.bat chalao. & pause & exit /b 1)
echo Panel shuru ho raha hai... Ye window band mat karna.
%PY% panel.py
echo.
echo Panel band ho gaya. Upar likhi line ka screenshot bhejo.
pause
