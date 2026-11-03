@echo off
setlocal
cd /d "%~dp0"
if not defined RESEARCH_PYTHON set "RESEARCH_PYTHON=%LOCALAPPDATA%\venvs\research-gap-discovery\Scripts\python.exe"
if not exist "%RESEARCH_PYTHON%" (
  echo Python environment not found. Set RESEARCH_PYTHON to the full path of your existing virtual environment's python.exe.
  exit /b 1
)
set "PYTHONPATH=%~dp0src"
"%RESEARCH_PYTHON%" -m api %*
