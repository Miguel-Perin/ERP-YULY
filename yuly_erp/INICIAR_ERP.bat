@echo off
setlocal
cd /d "%~dp0"
title Yuly Rios - ERP de demonstracao
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)" >nul 2>&1
if not errorlevel 1 goto run_py
python -c "import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)" >nul 2>&1
if not errorlevel 1 goto run_python
echo Instale Python 3.12 ou superior pelo site oficial:
echo https://www.python.org/downloads/windows/
echo Depois, execute este arquivo novamente.
pause
exit /b 1
:run_py
py -3 iniciar_windows.py
goto finished
:run_python
python iniciar_windows.py
:finished
if errorlevel 1 echo O ERP nao iniciou. Confira a mensagem acima.
pause
