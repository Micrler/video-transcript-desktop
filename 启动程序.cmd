@echo off
setlocal
cd /d "%~dp0"
if not exist "C:\Software\Anaconda\pythonw.exe" (
  echo Python runtime not found: C:\Software\Anaconda\pythonw.exe
  pause
  exit /b 1
)
start "" "C:\Software\Anaconda\pythonw.exe" "%~dp0app.pyw"
