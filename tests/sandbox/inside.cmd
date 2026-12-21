@echo off
rem Sandbox LogonCommand (.wsb): runs inside.ps1 with Windows PowerShell 5.1 (the only PowerShell on a clean PC).
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File C:\wacb\in\inside.ps1
