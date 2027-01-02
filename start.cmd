@echo off
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
if /i not "%CONDA_DEFAULT_ENV%"=="jxmn" call conda activate jxmn
if /i not "%CONDA_DEFAULT_ENV%"=="jxmn" (echo Please activate jxmn and run python main.py & pause & exit /b 1)
python -B main.py
if errorlevel 1 pause
