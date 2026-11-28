@echo off
rem Removes WAC Court Booker. Runs from a copy in %TEMP%, since the app's folder (where this file may be) is deleted.
if /i not "%~1"=="--from-temp" (
  copy /y "%~dp0uninstall.ps1" "%TEMP%\wac-court-booker-uninstall.ps1" >nul
  copy /y "%~f0" "%TEMP%\wac-court-booker-uninstall.cmd" >nul
  "%TEMP%\wac-court-booker-uninstall.cmd" --from-temp %*
)
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%TEMP%\wac-court-booker-uninstall.ps1" %2 %3 %4
exit /b %errorlevel%
