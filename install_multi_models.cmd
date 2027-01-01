@echo off
cd /d "%~dp0"
setlocal
if "%~1"=="" goto all
if /i "%~1"=="nemotron" goto nemotron
if /i "%~1"=="moss" goto moss
if /i "%~1"=="dots" goto dots
exit /b 1
:all
call "%~f0" nemotron || exit /b 1
call "%~f0" moss || exit /b 1
call "%~f0" dots || exit /b 1
exit /b 0
:nemotron
call conda create -n jxmn-nemotron python=3.12 -y || exit /b 1
call conda run -n jxmn-nemotron python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128 || exit /b 1
call conda run -n jxmn-nemotron python -m pip install "git+https://github.com/huggingface/transformers" accelerate numpy || exit /b 1
exit /b 0
:moss
call conda create -n jxmn-moss python=3.12 -y || exit /b 1
call conda run -n jxmn-moss python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128 || exit /b 1
call conda run -n jxmn-moss python -m pip install "git+https://github.com/OpenMOSS/MOSS-Transcribe-Diarize.git" || exit /b 1
exit /b 0
:dots
call conda create -n jxmn-dots python=3.12 -y || exit /b 1
call conda run -n jxmn-dots python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128 || exit /b 1
call conda run -n jxmn-dots python -m pip install "dots.scribe[mini] @ git+https://github.com/studio-dots-ai/dots.scribe.git@eece12870cecc3bc68911c2dde66edd39a48ae8c" || exit /b 1
exit /b 0
