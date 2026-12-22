@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -m venv .venv || goto erro
".venv\Scripts\python.exe" -m pip install -e . || goto erro
call configurar.cmd
exit /b 0
:erro
echo A instalacao falhou. Confira se o Python 3.11 ou mais novo esta instalado.
pause
exit /b 1
