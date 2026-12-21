<#
.SYNOPSIS
  Installs or updates WAC Court Booker for the current Windows user (run via setup.cmd).

.DESCRIPTION
  Finds Python 3.11+, else installs 3.13 (winget) or 3.14 (python.org, SHA-256 and
  signature checked). Creates the venv in %LOCALAPPDATA%\WAC Court Booker\venv and installs
  the app. Downloads the app's Chromium. Registers the toast name, Start-menu shortcut and
  uninstall entry, and re-saves the scheduled tasks. Starts the wizard unless -NoWizard.
  Re-run to update; bookings and logins are kept.

.PARAMETER NoWizard
  Install only; don't start the wizard.
.PARAMETER Dev
  Editable install from this folder.
.PARAMETER AppHome
  Install folder, instead of %LOCALAPPDATA%\WAC Court Booker.
.PARAMETER DesktopShortcut
  Auto (default): first install adds a desktop shortcut; updates refresh it only if present.
  Yes: create it now. No: no shortcut, updates don't add one. 'Ask' is an alias for Auto.
#>
param(
    [switch]$NoWizard,
    [switch]$Dev,
    [string]$AppHome,
    [ValidateSet('Auto', 'Ask', 'Yes', 'No')][string]$DesktopShortcut = 'Auto'
)
$ErrorActionPreference = 'Stop'
$src = $PSScriptRoot
$app = if ($AppHome) { $AppHome } else { Join-Path $env:LOCALAPPDATA 'WAC Court Booker' }
New-Item -ItemType Directory -Force (Join-Path $app 'logs') | Out-Null
Start-Transcript -Path (Join-Path $app 'logs\setup.log') -Append | Out-Null

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }

function Test-Python($exe) {
    try {
        $ok = & $exe -c "import sys; print(sys.version_info >= (3, 11))" 2>$null
        return ($LASTEXITCODE -eq 0 -and "$ok".Trim() -eq 'True')
    } catch { return $false }
}

function Find-Python {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in '3.14', '3.13', '3.12', '3.11') {
            try {
                $exe = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $exe) { return "$exe".Trim() }
            } catch { }
        }
    }
    # Per-user and machine-wide install folders, checked when py is not on PATH.
    foreach ($v in '314', '313', '312', '311') {
        foreach ($root in @((Join-Path $env:LOCALAPPDATA 'Programs\Python'), $env:ProgramFiles)) {
            $exe = Join-Path $root "Python$v\python.exe"
            if ((Test-Path $exe) -and (Test-Python $exe)) { return $exe }
        }
    }
    return $null
}

function Install-PythonFromPythonOrg {
    # python.org installer, current user, no admin. Checks: pinned SHA-256, PSF Authenticode signature.
    $version = '3.14.10'
    $builds = @{
        'amd64' = '92480239264744FE0386A1BD8275786FEFA126E3129E56A68E22B52C73329965'
        'arm64' = '5B9547E4EDAE2F6FB2FBFEC5E26CF91B4EA191E3B07F7727D5A2C5C2CCA93ED3'
    }
    $arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'amd64' }
    $name = "python-$version-$arch.exe"
    $exe = Join-Path $env:TEMP $name
    try {
        $ProgressPreference = 'SilentlyContinue'
        Invoke-WebRequest "https://www.python.org/ftp/python/$version/$name" -OutFile $exe
        if ((Get-FileHash $exe -Algorithm SHA256).Hash -ne $builds[$arch]) {
            throw "the Python download didn't match its expected checksum"
        }
        $sig = Get-AuthenticodeSignature $exe
        if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'O=Python Software Foundation') {
            throw "the Python download isn't signed by the Python Software Foundation"
        }
        # /passive: progress bar, no prompts. Features: core, exe, lib (venv, ensurepip), launcher.
        # Excluded: docs, Tcl/Tk, dev headers, test, pip, debug, symbols, shortcuts.
        Write-Host "Installing Python $version. A Python progress window shows while it works."
        $p = Start-Process $exe -Wait -PassThru -ArgumentList @(
            '/passive', 'InstallAllUsers=0', 'PrependPath=1', 'Include_launcher=1',
            'InstallLauncherAllUsers=0', 'Include_doc=0', 'Include_tcltk=0', 'Include_dev=0',
            'Include_test=0', 'Include_pip=0', 'Include_debug=0', 'Include_symbols=0',
            'Shortcuts=0', 'AssociateFiles=0')
        if ($p.ExitCode) { throw "the Python installer stopped with code $($p.ExitCode)" }
    }
    finally { Remove-Item $exe -ErrorAction SilentlyContinue }
    return $version
}

function Update-PathFromRegistry {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
                [Environment]::GetEnvironmentVariable('Path', 'User') + ';' +
                (Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps')
}

function Note-Install($key, $value) {
    # Records in install.json what setup installed. Sets key only if absent; the app also writes this file.
    $f = Join-Path $app 'install.json'
    $rec = @{}
    if (Test-Path $f) { try { $rec = Get-Content $f -Raw | ConvertFrom-Json -AsHashtable } catch { $rec = @{} } }
    if (-not $rec.ContainsKey($key)) { $rec[$key] = $value; $rec | ConvertTo-Json | Set-Content $f -Encoding UTF8 }
}

try {
    Write-Host "WAC Court Booker setup" -ForegroundColor Green
    Write-Host "Installing to $app"
    $pwshNote = Join-Path $app 'installed-pwsh.txt'
    if (Test-Path $pwshNote) { Note-Install 'pwsh' ((Get-Content $pwshNote -Raw).Trim()); Remove-Item $pwshNote -Force }
    # Files from a downloaded zip carry the "from the internet" mark; clear it.
    Get-ChildItem -Path $src -Recurse -File | Unblock-File -ErrorAction SilentlyContinue

    Step "Python"
    $py = Find-Python
    $haveWinget = [bool](Get-Command winget -ErrorAction SilentlyContinue)
    $hadLauncher = [bool](Get-Command py -ErrorAction SilentlyContinue)
    if (-not $py -and $haveWinget) {
        Write-Host "Python 3.11 or newer isn't installed. Installing Python 3.13 (this takes a minute)..."
        winget install --id Python.Python.3.13 -e --source winget --scope user --silent --accept-source-agreements --accept-package-agreements
        Update-PathFromRegistry
        $py = Find-Python
        if ($py) { Note-Install 'python' 'winget'; if (-not $hadLauncher) { Note-Install 'py_launcher' 'yes' } }
    }
    if (-not $py) {
        if ($haveWinget) { Write-Host "winget didn't install it; downloading Python from python.org instead..." }
        else { Write-Host "Python 3.11 or newer isn't installed. Downloading it from python.org (this takes a minute)..." }
        $pyVersion = Install-PythonFromPythonOrg
        Update-PathFromRegistry
        $py = Find-Python
        if ($py) { Note-Install 'python' 'python.org'; Note-Install 'python_version' $pyVersion; if (-not $hadLauncher) { Note-Install 'py_launcher' 'yes' } }
    }
    if (-not $py) {
        throw "Python couldn't be installed automatically. Install Python 3.13 from python.org (tick 'Add to PATH'), then run setup.cmd again."
    }
    Write-Host "Using $py"

    Step "App environment"
    $venv = Join-Path $app 'venv'
    $vpy = Join-Path $venv 'Scripts\python.exe'
    # Replacing app files needs the app closed. Waits for it to close; never stops it.
    $venvDir = (Join-Path $venv '') -replace '\\$', ''
    function Get-AppProcess {
        @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
            $_.Path -and $_.Path.StartsWith($venvDir + '\', [StringComparison]::OrdinalIgnoreCase) })
    }
    # Asks the page server to quit (port and token from web.json).
    $webInfo = Join-Path $app 'web.json'
    if ((Get-AppProcess).Count -and (Test-Path $webInfo)) {
        try {
            $wi = Get-Content $webInfo -Raw | ConvertFrom-Json
            Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$($wi.port)/api/quit" -ContentType 'application/json' `
                -Headers @{ 'X-WACB-Token' = $wi.token } -Body '{}' -TimeoutSec 5 | Out-Null
            $until = (Get-Date).AddSeconds(15)
            while ((Get-AppProcess).Count -and (Get-Date) -lt $until) { Start-Sleep 1 }
        } catch { }
    }
    if ((Get-AppProcess).Count) {
        Write-Host "WAC Court Booker is open. Close its window to continue (if a booking or a check is running, wait for it to finish)." -ForegroundColor Yellow
        $until = (Get-Date).AddMinutes(5)
        while ((Get-AppProcess).Count -and (Get-Date) -lt $until) { Start-Sleep 2 }
        if ((Get-AppProcess).Count) { throw "WAC Court Booker is still open. Close it, then run setup.cmd again." }
        Write-Host "Closed. Carrying on."
    }
    if ((Test-Path $vpy) -and -not (Test-Python $vpy)) {
        Write-Host "The app's Python environment is broken (Python was updated or removed); rebuilding it."
        Remove-Item -Recurse -Force $venv
    }
    if (-not (Test-Path $vpy)) { & $py -m venv $venv; if ($LASTEXITCODE) { throw "couldn't create $venv" } }
    & $vpy -m pip install --quiet --disable-pip-version-check --upgrade pip
    if ($Dev) { & $vpy -m pip install --quiet --disable-pip-version-check -e $src }
    else { & $vpy -m pip install --quiet --disable-pip-version-check --upgrade $src }
    if ($LASTEXITCODE) { throw "installing the app's Python packages failed (see above)" }

    Step "Browser"
    $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $app 'browsers'
    & $vpy -m playwright install --only-shell chromium
    if ($LASTEXITCODE) {
        Write-Host "The app's own browser didn't download (antivirus or a company network can block it)." -ForegroundColor Yellow
        Write-Host "The wizard will set it to use Microsoft Edge instead." -ForegroundColor Yellow
    }

    Step "Notifications and Start menu"
    $key = 'HKCU:\Software\Classes\AppUserModelId\WACCourtBooker'
    New-Item -Path $key -Force | Out-Null
    Set-ItemProperty -Path $key -Name DisplayName -Value 'WAC Court Booker'
    $sh = New-Object -ComObject WScript.Shell
    $icon = & $vpy -I -c "import pathlib, wacbooker; print(pathlib.Path(wacbooker.__file__).parent / 'web' / 'app.ico')"
    function Save-Shortcut($path) {
        $s = $sh.CreateShortcut($path)
        $s.TargetPath = Join-Path $venv 'Scripts\wac-booker-web.exe'
        if ($AppHome) { $s.Arguments = "--home `"$app`"" }
        $s.WorkingDirectory = $app
        $s.Description = 'Book WAC Hartland tennis courts when each booking window opens'
        if ($icon -and (Test-Path $icon)) { $s.IconLocation = "$icon,0" }
        $s.Save()
    }
    Save-Shortcut (Join-Path ([Environment]::GetFolderPath('Programs')) 'WAC Court Booker.lnk')
    Write-Host "Start-menu shortcut: WAC Court Booker"

    # Copies the uninstaller into the app folder (the Settings > Apps entry runs it).
    foreach ($f in 'uninstall.ps1', 'uninstall.cmd') {
        if (Test-Path (Join-Path $src $f)) { Copy-Item (Join-Path $src $f) (Join-Path $app $f) -Force }
    }
    $un = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\WACCourtBooker'
    New-Item -Path $un -Force | Out-Null
    $appVer = & $vpy -I -m wacbooker version
    $props = @{ DisplayName = 'WAC Court Booker'; DisplayVersion = "$appVer".Trim(); Publisher = 'WAC Court Booker';
                InstallLocation = $app; UninstallString = "`"$(Join-Path $app 'uninstall.cmd')`""; NoModify = 1; NoRepair = 1 }
    if ($icon -and (Test-Path $icon)) { $props.DisplayIcon = "$icon" }
    foreach ($k in $props.Keys) {
        $type = if ($props[$k] -is [int]) { 'DWord' } else { 'String' }
        New-ItemProperty -Path $un -Name $k -Value $props[$k] -PropertyType $type -Force | Out-Null
    }
    Write-Host "Uninstall: Settings > Apps > WAC Court Booker"

    # Desktop shortcut: first install creates it. Updates refresh it if present, never recreate it. 'Ask' = Auto.
    $desk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'WAC Court Booker.lnk'
    $choiceFile = Join-Path $app 'desktop-shortcut.txt'
    $want = $DesktopShortcut
    if ($want -in 'Auto', 'Ask') {
        $choice = if (Test-Path $choiceFile) { (Get-Content $choiceFile -Raw).Trim() } else { '' }
        if (Test-Path $desk) { $want = 'Yes' }
        elseif (-not $choice) { $want = 'Yes'; Set-Content $choiceFile 'Yes' }   # first install
        else { $want = 'No' }   # deleted, or turned off with -DesktopShortcut No
    } else {
        Set-Content $choiceFile $want
    }
    if ($want -eq 'Yes') {
        Save-Shortcut $desk
        Write-Host "Desktop shortcut: WAC Court Booker"
    }

    # Re-saves scheduled tasks so new start times apply now. Failure is not fatal.
    Step "Scheduled tasks"
    $rargs = @('-I', '-m', 'wacbooker')
    if ($AppHome) { $rargs += @('--home', $app) }
    & $vpy @rargs refresh-tasks
    if ($LASTEXITCODE) { Write-Host "The scheduled tasks weren't refreshed. Open the app and press Save to refresh them." -ForegroundColor Yellow }

    $ver = & $vpy -m wacbooker version
    Write-Host "`nInstalled WAC Court Booker $ver." -ForegroundColor Green

    if (-not $NoWizard) {
        # Opens the app page (a first install starts at the welcome steps).
        $wargs = @()
        if ($AppHome) { $wargs += @('--home', "`"$app`"") }
        $web = Join-Path $venv 'Scripts\wac-booker-web.exe'
        if ($wargs.Count) { Start-Process $web -ArgumentList $wargs } else { Start-Process $web }
        Write-Host "WAC Court Booker is opening in its own window. You can close this one."
    }
    exit 0
}
catch {
    Write-Host "`nSetup stopped: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
finally {
    Stop-Transcript | Out-Null
}
