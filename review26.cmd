@echo off
cd /d "%~dp0"
if /i not "%CONDA_DEFAULT_ENV%"=="jxmn" call conda activate jxmn
if /i not "%CONDA_DEFAULT_ENV%"=="jxmn" (echo Please activate jxmn first. & pause & exit /b 1)
echo 1   Review with audio only
echo 2   Review with speaker votes
echo 3   Votes + temporary Ahua sample test
choice /C 123 /N /M "1 / 2 / 3 : "
if errorlevel 4 exit /b 1
if errorlevel 3 (python review26.py --trial) else if errorlevel 2 (python review26.py) else (python review26.py --audio)
pause
