<#
.SYNOPSIS
  Installs WAC Court Booker in Windows Sandbox (clean Windows) and checks it, unattended.

.DESCRIPTION
  Builds a release-style zip from the working tree (or uses -Zip), maps it read-only into
  Windows Sandbox, and runs tests\sandbox\inside.ps1 at sign-in: setup.cmd -NoWizard, then
  checks of PowerShell 7, Python, self-test, check, rebuild-tasks, a Task Scheduler run,
  the menu, a second setup run, and the offline unit tests.

  Default mode never signs in to the club site (the sandbox login has no password, so no
  booking is possible). Results: .sandbox\<time>\out (report.json, logs).

  Requires the Windows Sandbox feature and no other running sandbox.

.PARAMETER Zip
  Test this release zip instead of building one from the working tree.
.PARAMETER TimeoutMinutes
  Give up waiting after this many minutes (default 40).
.PARAMETER KeepOpen
  Leave the sandbox open afterwards. Closing it discards its contents.
.PARAMETER HandsOn
  Run setup with its wizard for a person to type a club login; READY appears when the wizard
  waits. Then read-only signed-in checks run (sign-in, buddies, clock, dry run). Password stays
  in the sandbox's Credential Manager. Waits up to 2 hours. Sandbox stays open, for -Reuse.
.PARAMETER Reuse
  Update the sandbox left open by -KeepOpen or -HandsOn: new zip via setup.cmd -NoWizard (update),
  then checks again, signed-in ones too if a login was typed. Skips first-install checks.
.PARAMETER Uninstall
  After the checks, run the uninstaller and check nothing is left. Clean runs only (not -Reuse).
#>
param(
    [string]$Zip,
    [int]$TimeoutMinutes = 40,
    [switch]$KeepOpen,
    [switch]$HandsOn,
    [switch]$Reuse,
    [switch]$Uninstall
)
if ($HandsOn -and $TimeoutMinutes -lt 150) { $TimeoutMinutes = 150 }
if ($HandsOn) { $KeepOpen = $true }
if ($Reuse -and $HandsOn) { throw "-Reuse uses the login already typed into the open sandbox; leave out -HandsOn." }
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$version = ((Select-String -Path (Join-Path $repo 'wacbooker\__init__.py') -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value)
$current = Join-Path $repo '.sandbox\current.json'   # record of the sandbox left open, if any
$stamp = Get-Date -Format yyyyMMdd-HHmmss
if ($Reuse) {
    if (-not (Test-Path $current)) { throw "No open sandbox to reuse. Run once with -KeepOpen or -HandsOn first." }
    $cur = Get-Content $current -Raw | ConvertFrom-Json
    $run, $inDir = $cur.run, $cur.inDir
    $outDir = Join-Path $cur.outDir "update-$stamp"   # seen in the sandbox as C:\wacb\out\update-<time>
    $KeepOpen = $true
} else {
    $run = Join-Path $repo ".sandbox\$stamp"
    $inDir = Join-Path $run 'in'
    $outDir = Join-Path $run 'out'
}
New-Item -ItemType Directory -Force $inDir, $outDir | Out-Null

if (-not (Get-Command WindowsSandbox.exe -ErrorAction SilentlyContinue)) {
    throw "Windows Sandbox isn't turned on. Turn on the 'Windows Sandbox' feature, restart, then try again."
}
$wsb = Get-Command wsb.exe -ErrorAction SilentlyContinue
function Get-SandboxIds {
    if (-not $wsb) { return @() }
    $j = & wsb.exe list --raw 2>$null | ConvertFrom-Json -ErrorAction SilentlyContinue
    return @($j.WindowsSandboxEnvironments | ForEach-Object { $_.Id })
}
$running = @(Get-SandboxIds)
if ($Reuse) {
    if (-not $wsb) { throw "-Reuse needs the wsb command (the Windows Sandbox CLI, Windows 11 24H2 or later)." }
    if (-not $running.Count) {
        Remove-Item $current -ErrorAction SilentlyContinue
        throw "That sandbox was closed. Run a full test again."
    }
    # Only this run's zip, so the driver can't pick an older one.
    Get-ChildItem $inDir -Filter 'wac-court-booker-*.zip' | Remove-Item -Force
} elseif ($running.Count -or (Get-Process WindowsSandboxRemoteSession -ErrorAction SilentlyContinue)) {
    throw "A Windows Sandbox is already running. Close it first (Windows allows only one), or use -Reuse."
}

# The zip under test.
if ($Zip) {
    Copy-Item $Zip $inDir
    if ((Split-Path $Zip -Leaf) -match 'wac-court-booker-(.+)\.zip') { $version = $Matches[1] }
} else {
    # Tracked or new non-ignored files, minus export-ignore (as in a release zip).
    $name = "wac-court-booker-$version"
    $stage = Join-Path $run "stage\$name"
    Push-Location $repo
    try {
        $all = @(git ls-files --cached --others --exclude-standard | Where-Object { Test-Path $_ -PathType Leaf })
        # Paths passed as arguments; piping them adds a CR to each, so none match.
        $ignored = @(git check-attr export-ignore -- @all | Where-Object { $_ -match ': export-ignore: set$' } |
            ForEach-Object { $_ -replace ': export-ignore: set$', '' })
        $files = $all | Where-Object { $ignored -notcontains $_ }
        foreach ($f in $files) {
            $dest = Join-Path $stage $f
            New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
            Copy-Item $f $dest
        }
    } finally { Pop-Location }
    Compress-Archive -Path $stage -DestinationPath (Join-Path $inDir "$name.zip")
    Remove-Item -Recurse -Force (Join-Path $run 'stage')
}
Set-Content (Join-Path $inDir 'expected-version.txt') $version
Remove-Item (Join-Path $inDir 'interactive.txt'), (Join-Path $inDir 'update.txt'), (Join-Path $inDir 'uninstall.flag') -ErrorAction SilentlyContinue
if ($HandsOn) { Set-Content (Join-Path $inDir 'interactive.txt') 'hands-on' }
if ($Reuse) { Set-Content (Join-Path $inDir 'update.txt') "update-$stamp" }
if ($Uninstall -and $Reuse) { Write-Warning "-Uninstall is ignored with -Reuse: the sandbox can't be reused after an uninstall." }
elseif ($Uninstall) { New-Item -ItemType File (Join-Path $inDir 'uninstall.flag') | Out-Null }
foreach ($f in 'inside.cmd', 'inside.ps1', 'make_booking.py', 'cleanup_old.py') { Copy-Item (Join-Path $PSScriptRoot $f) $inDir }
# Unit tests are not in the zip: copied as dev\tests with pyproject.toml (the version test reads it).
$devDir = Join-Path $inDir 'dev'
Remove-Item -Recurse -Force $devDir -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $devDir | Out-Null
Copy-Item (Join-Path $repo 'tests') $devDir -Recurse -Exclude 'sandbox'
Remove-Item -Recurse -Force (Join-Path $devDir 'tests\sandbox') -ErrorAction SilentlyContinue
Copy-Item (Join-Path $repo 'pyproject.toml') $devDir

$config = Join-Path $run 'test.wsb'
@"
<Configuration>
  <MemoryInMB>4096</MemoryInMB>
  <Networking>Enable</Networking>
  <MappedFolders>
    <MappedFolder><HostFolder>$inDir</HostFolder><SandboxFolder>C:\wacb\in</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$outDir</HostFolder><SandboxFolder>C:\wacb\out</SandboxFolder><ReadOnly>false</ReadOnly></MappedFolder>
  </MappedFolders>
  <LogonCommand><Command>cmd.exe /c C:\wacb\in\inside.cmd</Command></LogonCommand>
</Configuration>
"@ | Set-Content $config -Encoding UTF8

if ($Reuse) {
    # Same sandbox and sign-in session: run the driver again, in update mode.
    Write-Host "Updating the open sandbox to WAC Court Booker $version. Results: $outDir"
    # One argument string with the command quoted: Start-Process doesn't quote array items,
    # so the command would otherwise reach wsb split at its spaces.
    Start-Process wsb.exe -WindowStyle Hidden -ArgumentList ("exec --id $($running[0]) -r ExistingLogin " +
        '-c "cmd.exe /c C:\wacb\in\inside.cmd"')
} else {
    Write-Host "Testing WAC Court Booker $version in Windows Sandbox. Results: $outDir"
    Start-Process WindowsSandbox.exe -ArgumentList "`"$config`""
    @{ run = $run; inDir = $inDir; outDir = $outDir } | ConvertTo-Json | Set-Content $current
}

$progress = Join-Path $outDir 'progress.log'
$done = Join-Path $outDir 'done.json'
$shown = 0
$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
while ((Get-Date) -lt $deadline -and -not (Test-Path $done)) {
    Start-Sleep 5
    if (Test-Path $progress) {
        # The sandbox may be writing it right now; try again next round.
        try { $lines = @(Get-Content $progress -ErrorAction Stop) } catch { continue }
        $lines | Select-Object -Skip $shown | ForEach-Object { Write-Host "  $_" }
        $shown = $lines.Count
    }
}
if (Test-Path $progress) { Get-Content $progress | Select-Object -Skip $shown | ForEach-Object { Write-Host "  $_" } }

if (-not $KeepOpen) {
    foreach ($id in Get-SandboxIds) { & wsb.exe stop --id $id 2>$null | Out-Null }
    Get-Process WindowsSandboxRemoteSession, WindowsSandboxClient -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Remove-Item $current -ErrorAction SilentlyContinue
} else {
    Write-Host "The sandbox stays open. -Reuse updates just the app in it next time."
}

if (-not (Test-Path $done)) {
    Write-Host "Timed out after $TimeoutMinutes minutes. Partial results: $outDir" -ForegroundColor Red
    exit 2
}
$sum = Get-Content $done -Raw | ConvertFrom-Json
$colour = if ($sum.failed) { 'Red' } else { 'Green' }
Write-Host "`n$($sum.passed) passed, $($sum.failed) failed. Details: $outDir" -ForegroundColor $colour
exit ([int]($sum.failed -gt 0))
