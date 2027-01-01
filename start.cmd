@echo off
cd /d "%~dp0"
if /i not "%CONDA_DEFAULT_ENV%"=="jxmn" call conda activate jxmn
if /i not "%CONDA_DEFAULT_ENV%"=="jxmn" (echo Please run python menu.py in the jxmn environment. & pause & exit /b 1)
python menu.py
pause
