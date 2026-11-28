@echo off
rem Removes WAC Court Booker. A copy of uninstall.ps1 runs from %TEMP%, since the app's folder is deleted.
copy /y "%~dp0uninstall.ps1" "%TEMP%\wac-court-booker-uninstall.ps1" >nul & "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%TEMP%\wac-court-booker-uninstall.ps1" %* & exit /b
