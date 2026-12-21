# Test driver for Windows Sandbox (clean Windows). Windows PowerShell 5.1 syntax (the only PowerShell on a clean PC).
# Installs the release zip via setup.cmd and checks each step. Default mode never signs in to the club site
# (the test login has no password, so no court can be booked).
# Output in C:\wacb\out (mapped to host): progress.log, report.json, done.json, logs.
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$in = 'C:\wacb\in'
$out = 'C:\wacb\out'
$app = Join-Path $env:LOCALAPPDATA 'WAC Court Booker'
$exe = Join-Path $app 'venv\Scripts\wac-booker.exe'
$vpy = Join-Path $app 'venv\Scripts\python.exe'
$expected = (Get-Content (Join-Path $in 'expected-version.txt') -Raw).Trim()
# interactive.txt present: a person completes the wizard (club login), then read-only signed-in checks
# (sign-in, buddies, clock, dry run).
$interactive = Test-Path (Join-Path $in 'interactive.txt')
# update.txt present (host -Reuse): run setup.cmd over the existing install as an update, then check again.
# Results go to the subfolder named in update.txt.
$updateFile = Join-Path $in 'update.txt'
$update = Test-Path $updateFile
if ($update) {
    $interactive = $false
    $out = Join-Path $out ((Get-Content $updateFile -Raw).Trim())
    New-Item -ItemType Directory -Force $out | Out-Null
}
$results = New-Object System.Collections.ArrayList
# UTF-8 without BOM for piped input, so menu answers arrive unchanged.
$OutputEncoding = New-Object System.Text.UTF8Encoding $false
[Console]::InputEncoding = $OutputEncoding

function Log($m) {
    $line = "$(Get-Date -Format HH:mm:ss) $m"
    Add-Content (Join-Path $out 'progress.log') $line
    Write-Host $line
}
function Rec($step, $ok, $detail) {
    [void]$results.Add([pscustomobject]@{ step = $step; ok = [bool]$ok; detail = "$detail" })
    $word = if ($ok) { 'PASS' } else { 'FAIL' }
    Log "$word  $step  $detail"
    ConvertTo-Json -InputObject @($results) -Depth 3 | Set-Content (Join-Path $out 'report.json') -Encoding UTF8
}
function Run-Native($file, [string[]]$argv, $logName, $stdin = $null) {
    if ($null -ne $stdin) { $o = $stdin | & $file @argv 2>&1 | ForEach-Object { "$_" } }
    else { $o = & $file @argv 2>&1 | ForEach-Object { "$_" } }
    $code = $LASTEXITCODE
    $o | Set-Content (Join-Path $out $logName) -Encoding UTF8
    return @{ code = $code; text = ($o -join "`n") }
}
function Run-Setup($logName, [switch]$Wizard, [string]$Extra = '') {
    # Runs setup like a double-click (visible window). Unattended: stdin from nul, so a 'pause' can't hang.
    # -Wizard: READY goes to progress.log once the wizard is up. Copies this run's part of logs\setup.log
    # to $logName. Returns the exit code, or -1 on timeout.
    $log = Join-Path $app 'logs\setup.log'
    $before = if (Test-Path $log) { (Get-Item $log).Length } else { 0 }
    if ($Wizard) {
        # Waits for setup to exit (30 min max), then for a username: line in bookings.yaml (120 min max).
        $p = Start-Process cmd.exe -ArgumentList "/c `"`"$setupCmd`"`"" -PassThru -WindowStyle Normal
        $timedOut = -not $p.WaitForExit(30 * 60 * 1000)
        if (-not $timedOut) {
            Log "READY: the app's page is open and waiting for the club login"
            $cfgFile = Join-Path $app 'bookings.yaml'
            $limit = (Get-Date).AddMinutes(120)
            while ((Get-Date) -lt $limit -and -not ((Test-Path $cfgFile) -and (Get-Content $cfgFile -Raw) -match '(?m)^\s*username:')) { Start-Sleep 3 }
            Start-Sleep 90   # the login test and buddy list run right after
        }
    } else {
        $p = Start-Process cmd.exe -ArgumentList "/c `"`"$setupCmd`" -NoWizard $Extra <nul`"" -PassThru -WindowStyle Normal
        $timedOut = -not $p.WaitForExit(30 * 60 * 1000)
    }
    if ($timedOut) { $p.Kill() }
    if (Test-Path $log) {
        $fs = [IO.File]::Open($log, 'Open', 'Read', 'ReadWrite')
        try { [void]$fs.Seek($before, 'Begin'); $text = (New-Object IO.StreamReader($fs)).ReadToEnd() } finally { $fs.Close() }
        Set-Content (Join-Path $out $logName) $text -Encoding UTF8
    }
    if ($timedOut) { return -1 }
    return $p.ExitCode
}

try {
    Log "Sandbox test of WAC Court Booker $expected"

    # 0. What a clean PC has.
    $has = @{
        winget = [bool](Get-Command winget -ErrorAction SilentlyContinue)
        pwsh   = [bool](Get-Command pwsh -ErrorAction SilentlyContinue)
        py     = [bool](Get-Command py -ErrorAction SilentlyContinue)
        python = [bool](Get-Command python -ErrorAction SilentlyContinue)
    }
    $hasText = ($has.GetEnumerator() | Sort-Object Name | ForEach-Object { "$($_.Name)=$($_.Value)" }) -join ' '
    if ($update) { Log "update of an earlier install ($hasText)" }
    else { Rec 'clean PC' (-not ($has.pwsh -or $has.py)) $hasText }

    # 1. Unzip the release zip; add Zone.Identifier (internet mark) to each file. Update: fresh Downloads subfolder.
    $dl = Join-Path $env:USERPROFILE 'Downloads'
    if ($update) { $dl = Join-Path $dl ("update-" + (Get-Date -Format yyyyMMdd-HHmmss)) }
    New-Item -ItemType Directory -Force $dl | Out-Null
    $zip = Get-ChildItem $in -Filter 'wac-court-booker-*.zip' | Sort-Object LastWriteTime | Select-Object -Last 1
    Copy-Item $zip.FullName $dl
    Expand-Archive (Join-Path $dl $zip.Name) -DestinationPath $dl -Force
    $src = Join-Path $dl ([IO.Path]::GetFileNameWithoutExtension($zip.Name))
    Get-ChildItem $src -Recurse -File | ForEach-Object {
        Set-Content -Path $_.FullName -Stream Zone.Identifier -Value "[ZoneTransfer]`r`nZoneId=3"
    }
    $setupCmd = Join-Path $src 'setup.cmd'
    Rec 'unzip' (Test-Path $setupCmd) $src

    # 2. Setup from nothing (hands-on mode: with the wizard, answered by a person).
    $t0 = Get-Date
    $code = if ($interactive) { Run-Setup 'setup-console.txt' -Wizard } else { Run-Setup 'setup-console.txt' }
    $mins = [math]::Round(((Get-Date) - $t0).TotalMinutes, 1)
    Copy-Item (Join-Path $app 'logs\setup.log') (Join-Path $out 'setup.log') -ErrorAction SilentlyContinue
    $console = Get-Content (Join-Path $out 'setup-console.txt') -Raw -ErrorAction SilentlyContinue
    $what = if ($update) { 'setup.cmd (update)' } else { 'setup.cmd (first install)' }
    Rec $what ($code -eq 0 -and $console -match 'Installed WAC Court Booker') "exit $code after $mins min"

    $privatePwsh = Join-Path $app 'pwsh\pwsh.exe'
    $machinePwsh = Join-Path $env:ProgramFiles 'PowerShell\7\pwsh.exe'
    $which = if (Test-Path $machinePwsh) { $machinePwsh } elseif (Test-Path $privatePwsh) { $privatePwsh } else { 'none' }
    Rec 'PowerShell 7 installed' ($which -ne 'none') $which

    $pyv = if (Test-Path $vpy) { (& $vpy -c "import sys,platform; print(platform.python_version(), sys._base_executable)") } else { 'no venv' }
    Rec 'Python and app environment' (Test-Path $exe) "$pyv"

    if (-not (Test-Path $exe)) { throw "setup didn't install the app; see setup-console.txt and setup.log" }

    # 3. Version.
    $r = Run-Native $exe @('version') 'version.txt'
    Rec 'version' ($r.code -eq 0 -and $r.text.Trim() -eq $expected) $r.text.Trim()

    # 4. Self-test: browser starts and reaches the club's sign-in page (no sign-in), toast shows.
    $r = Run-Native $exe @('selftest', '--browser', '--toast', '--out', (Join-Path $out 'selftest.json')) 'selftest.txt'
    $st = Get-Content (Join-Path $out 'selftest.json') -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
    Rec 'selftest: browser' ($st.browser_ok -eq $true) "browser_ok=$($st.browser_ok)"
    Rec 'selftest: toast' ($st.toast_shown -eq $true) "toast_shown=$($st.toast_shown)"
    Rec 'selftest: app folder' ($st.home_writable -eq $true -and $st.log_file -eq $true) "home_writable=$($st.home_writable) log_file=$($st.log_file) wake_timers=$($st.wake_timers)"

    # 4b. Signed-in read-only checks: login typed into the wizard (hands-on), or an update run that finds one.
    # Remove the test login, bookings and tasks that earlier runs left in the app folder.
    $clean = Run-Native $vpy @((Join-Path $in 'cleanup_old.py')) 'cleanup.txt'
    if ($clean.text -match 'removed') {
        Run-Native $exe @('rebuild-tasks') 'cleanup-rebuild-tasks.txt' | Out-Null
        Log "removed an earlier run's test login and bookings from the app folder"
    }

    $nick = $null
    $loginInfo = "$(& $vpy -c "from wacbooker import config; d, c = config.load(); x = c.logins[0] if c.logins else None; print(f'{x.nickname}|{x.username}' if x else '|')")".Trim()
    $firstLogin, $nickUser = $loginInfo -split '\|', 2
    if ($update -and $firstLogin -and $st.passwords_reachable.$firstLogin -eq $true) { $nick = $firstLogin }
    if ($interactive -or $nick) {
        $nick = $firstLogin
        $reach = if ($nick) { $st.passwords_reachable.$nick } else { $false }
        Rec 'login saved' ($nick -and $reach -eq $true) "login '$nick', password in Credential Manager=$reach"
        if ($nick) {
            $r = Run-Native $exe @('test-login', '--login', $nick) 'test-login.txt'
            Rec 'test-login (read-only)' ($r.code -eq 0) (($r.text -split "`n" | Where-Object { $_ -match 'Signed in|fail|error|couldn' } | Select-Object -First 1) -replace '\(\d+\)', '')
            $r = Run-Native $exe @('buddies', '--login', $nick) 'buddies.txt'
            Rec 'buddies (read-only)' ($r.code -eq 0) (($r.text -split "`n" | Where-Object { $_ -match 'budd' } | Select-Object -Last 1))
        }
        $r = Run-Native $exe @('clock') 'clock.txt'
        Rec 'clock' ($r.code -eq 0) ($r.text.Trim() -split "`n" | Select-Object -Last 1)
    }

    # 5. Test bookings go to scratch folder C:\wacb-test-home (task folder \WAC Court Booker\Test\), never the app folder:
    #    - login "test-no-password" (no password) with booking "Sandbox check";
    #    - with a signed-in login, paused booking "Sandbox dry run" on it (same username; password from Credential Manager).
    $realConfig = Join-Path $app 'bookings.yaml'
    $realBefore = if (Test-Path $realConfig) { (Get-FileHash $realConfig).Hash } else { '' }
    $scratch = 'C:\wacb-test-home'
    New-Item -ItemType Directory -Force $scratch | Out-Null
    if (-not (Test-Path (Join-Path $scratch 'browsers'))) {
        cmd.exe /c "mklink /J `"$scratch\browsers`" `"$app\browsers`"" | Out-Null   # junction to the app browser
    }
    $env:WACB_HOME = $scratch
    $env:WACB_TASK_FOLDER = '\WAC Court Booker\Test\'
    $mbArgs = @((Join-Path $in 'make_booking.py'))
    if ($nick) { $mbArgs += @('--dry-login', $nick, '--dry-user', $nickUser) }
    $r = Run-Native $vpy $mbArgs 'make-booking.txt'
    Rec 'write test bookings (scratch folder)' ($r.code -eq 0) $r.text.Trim()
    if ($nick) {
        $r = Run-Native $exe @('dry-run', '--booking', 'Sandbox dry run') 'dry-run.txt'
        Rec 'dry-run (read-only)' ($r.code -eq 0 -and $r.text -match 'show open|would go|no court') (($r.text -split "`n" | Where-Object { $_ -match 'min at|would go|Stopped' }) -join ' | ')
    }
    $r = Run-Native $exe @('check') 'check.txt'
    Rec 'check' ($r.code -eq 0 -and $r.text -match 'Sandbox check') "exit $($r.code)"
    $r = Run-Native $exe @('rebuild-tasks') 'rebuild-tasks.txt'
    $all = @(Get-ScheduledTask -TaskPath '\WAC Court Booker\Test\' -ErrorAction SilentlyContinue)
    foreach ($t in $all) { Export-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath | Set-Content (Join-Path $out "task-$($t.TaskName).xml") -Encoding UTF8 }
    $tasks = @($all | Where-Object { $_.TaskName -eq 'Booking - Sandbox check' })
    $dryOff = $true
    if ($nick) { $dryOff = @($all | Where-Object { $_.TaskName -eq 'Booking - Sandbox dry run' -and $_.State -eq 'Disabled' }).Count -eq 1 }
    Rec 'rebuild-tasks' ($r.code -eq 0 -and $tasks.Count -eq 1 -and $dryOff) "exit $($r.code), tasks: $((($all | ForEach-Object { "$($_.TaskName) [$($_.State)]" })) -join ', ')"
    Run-Native $exe @('tasks') 'tasks.txt' | Out-Null

    # 6. Task Scheduler runs the booking. No password: status not_booked, no club site contact.
    $resultsFile = Join-Path $scratch 'results.jsonl'
    if ($tasks.Count -ge 1) {
        $n0 = if (Test-Path $resultsFile) { @(Get-Content $resultsFile).Count } else { 0 }
        Start-ScheduledTask -TaskName $tasks[0].TaskName -TaskPath $tasks[0].TaskPath
        $deadline = (Get-Date).AddMinutes(3)
        while ((Get-Date) -lt $deadline -and -not ((Test-Path $resultsFile) -and @(Get-Content $resultsFile).Count -gt $n0)) { Start-Sleep 2 }
        Start-Sleep 2
        $last = if (Test-Path $resultsFile) { Get-Content $resultsFile | Select-Object -Last 1 | ConvertFrom-Json } else { $null }
        $info = Get-ScheduledTaskInfo -TaskName $tasks[0].TaskName -TaskPath $tasks[0].TaskPath
        $ok = $last -and $last.status -eq 'not_booked' -and "$($last.detail)$($last.message)" -match 'password'
        Rec 'scheduled run (no password)' $ok "result=$(if ($last) { $last | ConvertTo-Json -Compress } else { 'none' }) LastTaskResult=$($info.LastTaskResult)"
    } else { Rec 'scheduled run (no password)' $false 'no task to start' }

    # 7. Menu: typed answers "1", Enter, "0".
    $r = Run-Native $exe @('menu') 'menu.txt' "1`r`n`r`n0`r`n"
    Rec 'menu (show bookings, quit)' ($r.code -eq 0 -and $r.text -match 'Sandbox check') "exit $($r.code)"

    # 7a. Page server: serves / and /calendar, refuses /api/state without token, lists bookings, stops on /api/quit.
    $webOut = Join-Path $out 'web-server.txt'
    $wp = Start-Process $exe -ArgumentList 'web', '--no-open' -PassThru -WindowStyle Hidden -RedirectStandardOutput $webOut
    $url = $null
    foreach ($i in 1..30) { Start-Sleep 1; $line = Get-Content $webOut -ErrorAction SilentlyContinue | Select-String '^Open (http\S+)'; if ($line) { $url = $line.Matches[0].Groups[1].Value; break } }
    $webOk = $false; $detail = 'no address printed'
    if ($url) {
        $base = $url -replace '/#t=.*$', ''
        $tok = $url -replace '^.*#t=', ''
        try {
            $page = Invoke-WebRequest "$base/" -UseBasicParsing -TimeoutSec 10
            $cal = Invoke-WebRequest "$base/calendar" -UseBasicParsing -TimeoutSec 10
            $denied = try { Invoke-WebRequest "$base/api/state" -UseBasicParsing -TimeoutSec 10 | Out-Null; $false } catch { $true }
            $st = Invoke-RestMethod "$base/api/state" -Headers @{ 'X-WACB-Token' = $tok } -TimeoutSec 60
            $titles = @($st.bookings | ForEach-Object { $_.title }) -join '; '
            Invoke-RestMethod -Method Post "$base/api/quit" -Headers @{ 'X-WACB-Token' = $tok } -ContentType 'application/json' -Body '{}' -TimeoutSec 10 | Out-Null
            $stopped = $wp.WaitForExit(20000)
            $webOk = $page.Content -match 'WAC Court Booker' -and $cal.Content -match 'Available courts' -and $denied -and $st.version -eq $expected -and @($st.bookings).Count -ge 1 -and $stopped
            $detail = "page=$($page.StatusCode) calendar=$($cal.StatusCode) no-token refused=$denied version=$($st.version) bookings: $titles; stopped=$stopped"
        } catch { $detail = "error: $($_.Exception.Message)" }
    }
    if (-not $wp.HasExited) { Stop-Process -Id $wp.Id -Force -ErrorAction SilentlyContinue }
    Rec 'app page (web server)' $webOk $detail
    Remove-Item Env:\WACB_HOME, Env:\WACB_TASK_FOLDER

    # 7b. Real app folder (bookings.yaml, tasks) unchanged by the tests.
    $realAfter = if (Test-Path $realConfig) { (Get-FileHash $realConfig).Hash } else { '' }
    $stray = @(Get-ScheduledTask -TaskPath '\WAC Court Booker\' -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like 'Booking - Sandbox*' })
    $leak = if (Test-Path $realConfig) { (Get-Content $realConfig -Raw) -match 'test-no-password|nickname: sandbox|Sandbox check|Sandbox dry run' } else { $false }
    Rec 'own app folder untouched by tests' ($realBefore -eq $realAfter -and -not $leak -and -not $stray.Count) "bookings.yaml unchanged=$($realBefore -eq $realAfter), test entries in it=$leak, test tasks in the real folder=$($stray.Count)"

    # 8. Second setup run: update in place, bookings.yaml kept.
    $code = Run-Setup 'setup-console-2.txt'
    $kept = ((Test-Path $realConfig) -and (Get-FileHash $realConfig).Hash -eq $realAfter) -or (-not $realAfter)
    Rec 'setup.cmd again (update)' ($code -eq 0 -and $kept) "exit $code, bookings.yaml kept=$kept"
    $startLnk = Join-Path ([Environment]::GetFolderPath('Programs')) 'WAC Court Booker.lnk'
    $startSc = if (Test-Path $startLnk) { (New-Object -ComObject WScript.Shell).CreateShortcut($startLnk) } else { $null }
    $target = if ($startSc) { $startSc.TargetPath } else { '' }
    $sIcon = if ($startSc) { $startSc.IconLocation } else { '' }
    Rec 'Start-menu shortcut opens the page' ($target -eq (Join-Path (Split-Path $exe) 'wac-booker-web.exe') -and $sIcon -like '*\wacbooker\web\app.ico,0') "target=$target icon=$sIcon"
    # Desktop shortcut: created on first install, kept on update.
    $deskLnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'WAC Court Booker.lnk'
    $deskSc = if (Test-Path $deskLnk) { (New-Object -ComObject WScript.Shell).CreateShortcut($deskLnk) } else { $null }
    $dTarget = if ($deskSc) { $deskSc.TargetPath } else { '' }
    $dIcon = if ($deskSc) { $deskSc.IconLocation } else { '' }
    Rec 'desktop shortcut opens the page' ($dTarget -eq (Join-Path (Split-Path $exe) 'wac-booker-web.exe') -and $dIcon -like '*\wacbooker\web\app.ico,0') "target=$dTarget icon=$dIcon"

    # 9. Offline unit tests (pytest) on the app venv.
    Run-Native $vpy @('-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', 'pytest') 'pip-pytest.txt' | Out-Null
    # Tests are not in the zip: the host puts them and pyproject.toml in in\dev.
    Push-Location (Join-Path $in 'dev')
    $env:PYTHONDONTWRITEBYTECODE = '1'   # in\ is read-only
    $r = Run-Native $vpy @('-m', 'pytest', '-q', '-p', 'no:cacheprovider', "--junitxml=$(Join-Path $out 'pytest.xml')", 'tests') 'pytest.txt'
    Remove-Item Env:\PYTHONDONTWRITEBYTECODE
    Pop-Location
    $summary = ($r.text -split "`n" | Where-Object { $_ -match 'passed|failed|error' } | Select-Object -Last 1)
    Rec 'unit tests' ($r.code -eq 0) "$summary"

    # 10. Uninstall, if uninstall.flag is in $in (host -Uninstall creates it): seed what it removes,
    #     run uninstall.cmd -Yes, check nothing is left.
    if (Test-Path (Join-Path $in 'uninstall.flag')) {
        # Copy logs and results out before $app is deleted.
        foreach ($f in 'logs\wac-booker.log', 'results.jsonl', 'bookings.yaml') {
            Copy-Item (Join-Path $app $f) $out -ErrorAction SilentlyContinue
        }

        # Seed two saved passwords. Wake timers: off, then on via the app; uninstall must restore off.
        Run-Native $vpy @('-I', '-c', "import keyring; keyring.set_password('WAC Court Booker','sandbox-user','not-a-real-password'); keyring.set_password('WAC Court Booker email','me@example.com','not-a-real-password')") 'seed-creds.txt' | Out-Null
        powercfg /setacvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 0 | Out-Null
        powercfg /setdcvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 0 | Out-Null
        powercfg /setactive SCHEME_CURRENT | Out-Null
        $wakeBefore = (powercfg /q SCHEME_CURRENT SUB_SLEEP RTCWAKE | Select-String 'Current AC Power Setting Index').ToString()
        Run-Native $vpy @('-I', '-c', 'from wacbooker import scheduler; print(scheduler.enable_wake_timers())') 'seed-wake.txt' | Out-Null
        $wakeOn = (powercfg /q SCHEME_CURRENT SUB_SLEEP RTCWAKE | Select-String 'Current AC Power Setting Index').ToString()
        Rec 'uninstall: wake timers turned on first' ($wakeOn -ne $wakeBefore) "on=$($wakeOn.Trim())"
        Rec 'uninstall: seeded' ((cmdkey /list | Select-String 'WAC Court Booker').Count -ge 2) "creds=$((cmdkey /list | Select-String 'WAC Court Booker').Count)"

        $r = Run-Native 'cmd.exe' @('/c', (Join-Path $app 'uninstall.cmd'), '-Yes') 'uninstall.txt'
        Copy-Item (Join-Path $env:TEMP 'wac-court-booker-uninstall.log') $out -ErrorAction SilentlyContinue

        Rec 'uninstall: no errors from the .cmd' (-not ($r.text -match 'cannot find the path')) "exit=$($r.code), 'cannot find the path' in output=$($r.text -match 'cannot find the path')"
        Rec 'uninstall: app folder gone' ((-not (Test-Path $app)) -and $r.code -eq 0) "exit=$($r.code)"
        $left = @(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskPath -like '\WAC Court Booker\*' })
        Rec 'uninstall: tasks gone' ($left.Count -eq 0) "left=$($left.Count)"
        $c = @(cmdkey /list | Select-String 'WAC Court Booker')
        Rec 'uninstall: saved passwords gone' ($c.Count -eq 0) "left=$($c.Count)"
        $l = @((Join-Path ([Environment]::GetFolderPath('Programs')) 'WAC Court Booker.lnk'), (Join-Path ([Environment]::GetFolderPath('Desktop')) 'WAC Court Booker.lnk') | Where-Object { Test-Path $_ })
        $k = @('HKCU:\Software\Classes\AppUserModelId\WACCourtBooker', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\WACCourtBooker' | Where-Object { Test-Path $_ })
        Rec 'uninstall: shortcuts and registry gone' ($l.Count -eq 0 -and $k.Count -eq 0) "shortcuts=$($l.Count) keys=$($k.Count)"
        $wakeAfter = (powercfg /q SCHEME_CURRENT SUB_SLEEP RTCWAKE | Select-String 'Current AC Power Setting Index').ToString()
        Rec 'uninstall: wake timers back' ($wakeAfter -eq $wakeBefore) "before=$($wakeBefore.Trim()) after=$($wakeAfter.Trim())"
        $pyLeft = @((Join-Path $env:LOCALAPPDATA 'Programs\Python\Python314\python.exe'), (Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher\py.exe') | Where-Object { Test-Path $_ })
        Rec 'uninstall: Python and PowerShell 7 gone' ($pyLeft.Count -eq 0 -and -not (Test-Path (Join-Path $app 'pwsh\pwsh.exe'))) "python files left=$($pyLeft -join ', ')"
    }
}
catch {
    Rec 'driver' $false $_.Exception.Message
}
finally {
    foreach ($f in 'logs\wac-booker.log', 'results.jsonl', 'bookings.yaml') {
        Copy-Item (Join-Path $app $f) $out -ErrorAction SilentlyContinue
        Copy-Item (Join-Path 'C:\wacb-test-home' $f) (Join-Path $out ("test-" + (Split-Path $f -Leaf))) -ErrorAction SilentlyContinue
    }
    $failed = @($results | Where-Object { -not $_.ok }).Count
    ConvertTo-Json -InputObject @{ passed = $results.Count - $failed; failed = $failed } |
        Set-Content (Join-Path $out 'done.json') -Encoding UTF8
    Log "Done: $($results.Count - $failed) passed, $failed failed"
}
