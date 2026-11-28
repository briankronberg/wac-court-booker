<#
.SYNOPSIS
  Removes WAC Court Booker from this PC (run via uninstall.cmd, or from Windows Settings > Apps).

.DESCRIPTION
  Removes: the app's scheduled tasks, its saved passwords in Windows Credential Manager,
  its Start-menu and desktop shortcuts, its registry entries, and its folder (the app,
  its own Python environment and browser, your bookings, logs and history). Puts the
  wake-timer setting back the way it was before the app turned it on. Removes Python and
  PowerShell 7 too, but only if WAC Court Booker's setup installed them (it notes that in
  install.json); if they were already on this PC, they stay.

  Written for Windows PowerShell 5.1, so it can remove PowerShell 7.

.PARAMETER Yes
  Don't ask first.
.PARAMETER DryRun
  Only list what would be removed; change nothing.
.PARAMETER AppHome
  The app's folder, if it isn't %LOCALAPPDATA%\WAC Court Booker.
#>
param([switch]$Yes, [switch]$DryRun, [string]$AppHome)
$ErrorActionPreference = 'Continue'
$app = if ($AppHome) { $AppHome } else { Join-Path $env:LOCALAPPDATA 'WAC Court Booker' }
$logFile = Join-Path $env:TEMP 'wac-court-booker-uninstall.log'
$script:problems = 0
Add-Type -Namespace WacbUninstall -Name Cred -MemberDefinition @'
[DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
public static extern bool CredDelete(string target, int type, int flags);
'@

function Say($m) {
    Write-Host $m
    Add-Content -Path $logFile -Value "$(Get-Date -Format s) $m" -ErrorAction SilentlyContinue
}
function Act($what, [scriptblock]$do) {
    if ($DryRun) { Say "  would remove: $what"; return }
    try { & $do; Say "  removed: $what" }
    catch { $script:problems++; Say "  couldn't remove $what ($($_.Exception.Message))" }
}

# What setup and the app changed (install.json; installs before 0.6.6 have none).
$rec = @{}
$recFile = Join-Path $app 'install.json'
if (Test-Path $recFile) {
    try {
        $j = Get-Content $recFile -Raw | ConvertFrom-Json
        foreach ($p in $j.PSObject.Properties) { $rec[$p.Name] = $p.Value }
    } catch { }
}

$tasks = @(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskPath -like '\WAC Court Booker\*' })
$creds = @()
foreach ($line in (cmdkey /list)) {
    if ($line -match 'target=(.*WAC Court Booker.*)$') { $creds += $Matches[1].Trim() }
}
$links = @((Join-Path ([Environment]::GetFolderPath('Programs')) 'WAC Court Booker.lnk'),
           (Join-Path ([Environment]::GetFolderPath('Desktop')) 'WAC Court Booker.lnk')) | Where-Object { Test-Path $_ }
$keys = @('HKCU:\Software\Classes\AppUserModelId\WACCourtBooker',
          'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\WACCourtBooker') | Where-Object { Test-Path $_ }

Say "WAC Court Booker uninstall"
Say "This removes from this PC:"
Say "  - $($tasks.Count) scheduled task(s) in Task Scheduler > WAC Court Booker"
Say "  - $($creds.Count) saved password(s) in Windows Credential Manager"
Say "  - $($links.Count) shortcut(s)"
Say "  - the folder $app (the app, your bookings, logs and history)"
if ($rec.ContainsKey('wake_timers_before')) { Say "  - and puts the wake-timer setting back the way it was" }
if ($rec['python'] -in 'winget', 'python.org') { Say "  - Python, which WAC Court Booker's setup installed" }
if ($rec['pwsh'] -eq 'winget') { Say "  - PowerShell 7, which WAC Court Booker's setup installed" }
Say "Reservations already made on the club site are not touched."
if (-not $Yes -and -not $DryRun) {
    $a = Read-Host "Type YES to remove WAC Court Booker"
    if ($a -ne 'YES') { Say 'Nothing was removed.'; exit 1 }
}

# 1. Close the app (its page server stops when asked; anything else is stopped).
$venvDir = Join-Path $app 'venv'
function Get-AppProcess {
    @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Path -and $_.Path.StartsWith($venvDir + '\', [StringComparison]::OrdinalIgnoreCase) })
}
if ((Get-AppProcess).Count -and -not $DryRun) {
    $webInfo = Join-Path $app 'web.json'
    if (Test-Path $webInfo) {
        try {
            $wi = Get-Content $webInfo -Raw | ConvertFrom-Json
            Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$($wi.port)/api/quit" -ContentType 'application/json' `
                -Headers @{ 'X-WACB-Token' = $wi.token } -Body '{}' -TimeoutSec 5 | Out-Null
        } catch { }
        $until = (Get-Date).AddSeconds(15)
        while ((Get-AppProcess).Count -and (Get-Date) -lt $until) { Start-Sleep 1 }
    }
    foreach ($p in (Get-AppProcess)) { Act "running app process $($p.Id)" { Stop-Process -Id $p.Id -Force } }
}

# 2. Scheduled tasks, then their folders.
foreach ($t in $tasks) { Act "task $($t.TaskPath)$($t.TaskName)" { Unregister-ScheduledTask -TaskPath $t.TaskPath -TaskName $t.TaskName -Confirm:$false -ErrorAction Stop } }
if (-not $DryRun) {
    try {
        $svc = New-Object -ComObject Schedule.Service; $svc.Connect(); $root = $svc.GetFolder('\')
        foreach ($f in 'WAC Court Booker\Test', 'WAC Court Booker') { try { $root.DeleteFolder($f, 0) } catch { } }
    } catch { }
}

# 3. Saved passwords (club logins and the email account).
foreach ($c in $creds) {
    Act "saved password '$c'" {
        if (-not [WacbUninstall.Cred]::CredDelete($c, 1, 0)) {
            throw "Windows said $([Runtime.InteropServices.Marshal]::GetLastWin32Error())"
        }
    }
}

# 4. Shortcuts and registry entries.
foreach ($l in $links) { Act "shortcut $l" { Remove-Item -LiteralPath $l -Force -ErrorAction Stop } }
foreach ($k in $keys) { Act "registry $k" { Remove-Item -Path $k -Recurse -Force -ErrorAction Stop } }

# 5. Wake timers back the way they were.
if ($rec.ContainsKey('wake_timers_before')) {
    $w = $rec['wake_timers_before']
    Act "wake-timer setting (back to AC $($w.ac), DC $($w.dc))" {
        powercfg /setacvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE $w.ac
        powercfg /setdcvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE $w.dc
        powercfg /setactive SCHEME_CURRENT
    }
}

# 6. The app's folder (app, Python environment, browser, data, logs, its own PowerShell copy).
if (Test-Path $app) {
    Act "folder $app" {
        Remove-Item -LiteralPath $app -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path $app) { Start-Sleep 3; Remove-Item -LiteralPath $app -Recurse -Force -ErrorAction Stop }
    }
}

# 7. Prerequisites, only if setup installed them.
$py = $rec['python']
if ($py -eq 'winget') {
    Act 'Python 3.13 (installed by setup with winget)' {
        winget uninstall --id Python.Python.3.13 -e --silent --accept-source-agreements | Out-Null
        if ($LASTEXITCODE) { throw "winget said $LASTEXITCODE" }
    }
} elseif ($py -eq 'python.org') {
    $ver = "$($rec['python_version'])"
    $entries = @(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall' -ErrorAction SilentlyContinue |
        ForEach-Object { Get-ItemProperty $_.PSPath } |
        Where-Object { $_.DisplayName -like "Python $ver*" -and $_.BundleCachePath })
    if (-not $entries.Count) { Say "  Python ${ver}: its uninstall entry wasn't found; remove it in Settings > Apps if you like." }
    foreach ($e in $entries) {
        Act "$($e.DisplayName) (installed by setup from python.org)" {
            $p = Start-Process -FilePath $e.BundleCachePath -ArgumentList '/uninstall', '/passive' -Wait -PassThru
            if ($p.ExitCode) { throw "the Python uninstaller said $($p.ExitCode)" }
        }
    }
} else {
    Say "  Python: left as it is (it was on this PC before WAC Court Booker, or the install predates this record)."
}
if ($rec['py_launcher'] -eq 'yes') {
    # 1. Windows Installer's own list (per-user and per-machine products this user can see).
    $codes = @()
    try {
        $inst = New-Object -ComObject WindowsInstaller.Installer
        $t = $inst.GetType()
        foreach ($code in $inst.Products) {
            $name = $t.InvokeMember('ProductInfo', 'GetProperty', $null, $inst, @($code, 'ProductName'))
            if ($name -like 'Python Launcher*') { $codes += $code }
        }
    } catch { Say "  (Windows Installer list not readable: $($_.Exception.Message))" }
    # 2. The uninstall entries, if Windows Installer didn't list it.
    if (-not $codes.Count) {
        $codes = @(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall', 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall', 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall' -ErrorAction SilentlyContinue |
            ForEach-Object { Get-ItemProperty $_.PSPath } |
            Where-Object { $_.DisplayName -like 'Python Launcher*' -and $_.PSChildName -match '^\{.+\}$' } |
            ForEach-Object { $_.PSChildName })
    }
    if (-not $codes.Count) { Say "  Python Launcher: no installer entry found" }
    foreach ($code in ($codes | Select-Object -Unique)) {
        Act "Python Launcher $code (installed with Python by setup)" {
            $p = Start-Process msiexec.exe -ArgumentList '/x', $code, '/passive', '/norestart' -Wait -PassThru
            if ($p.ExitCode) { throw "the launcher's uninstaller said $($p.ExitCode)" }
        }
    }
    # 3. Setup installed it; if its files are still there (no working uninstall entry), remove them.
    $launcherDir = Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher'
    if (Test-Path $launcherDir) {
        Act "folder $launcherDir" { Remove-Item -LiteralPath $launcherDir -Recurse -Force -ErrorAction Stop }
    }
    $pyRoot = Join-Path $env:LOCALAPPDATA 'Programs\Python'
    if ((Test-Path $pyRoot) -and -not (Get-ChildItem $pyRoot -Force -ErrorAction SilentlyContinue)) {
        Act "empty folder $pyRoot" { Remove-Item -LiteralPath $pyRoot -Force -ErrorAction Stop }
    }
}
if ($rec['pwsh'] -eq 'winget') {
    Act 'PowerShell 7 (installed by setup with winget)' {
        winget uninstall --id Microsoft.PowerShell -e --silent --accept-source-agreements | Out-Null
        if ($LASTEXITCODE) { throw "winget said $LASTEXITCODE" }
    }
} elseif ($rec['pwsh'] -ne 'private') {
    Say "  PowerShell 7: left as it is (it was on this PC before WAC Court Booker, or the install predates this record)."
}

if ($DryRun) { Say 'Dry run: nothing was changed.'; exit 0 }
if ($script:problems) { Say "Done, but $($script:problems) thing(s) couldn't be removed (see above). Log: $logFile" }
else { Say "WAC Court Booker is removed. Log: $logFile" }
if (-not $Yes) { Read-Host 'Press Enter to close' | Out-Null }
exit ([int][bool]$script:problems)
