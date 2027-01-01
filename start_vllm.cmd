@echo off
cd /d "%~dp0"
if /i not "%CONDA_DEFAULT_ENV%"=="jxmn" call conda activate jxmn
if /i not "%CONDA_DEFAULT_ENV%"=="jxmn" (echo Please run python menu.py in the jxmn environment. & pause & exit /b 1)
set "JXMN_VLLM=1"
if not defined JXMN_WSL_DISTRO set "JXMN_WSL_DISTRO=Ubuntu"
python menu.py
pause
