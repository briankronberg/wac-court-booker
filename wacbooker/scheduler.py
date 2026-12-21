"""Windows Task Scheduler: one task per booking under \\WAC Court Booker\\.

Each task starts 15 minutes before its booking window W, wakes the PC, starts late
if the PC was off, and never runs two copies at once. Weekly bookings use a weekly
trigger at PC-local time, plus a one-time trigger for each week (two years ahead)
where daylight saving puts W earlier on the clock than usual; one-offs a single
trigger. All PowerShell work runs in pwsh (PowerShell 7).

Signed-out runs use logon type "Password": Windows stores the Windows
password with the task so the run can reach Credential Manager. Every
re-registration needs that password again; the menu asks once per session.
If the PC refuses (common on work PCs), tasks fall back to "signed in, screen
can be locked" and the reason is reported.
"""
from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from . import APP_NAME, clubtime, paths
from .config import Booking, Config, PartKey

# WACB_TASK_FOLDER lets tests use their own folder (e.g. \WAC Court Booker\Test\).
FOLDER = os.environ.get("WACB_TASK_FOLDER") or f"\\{APP_NAME}\\"
TEST_FOLDER = f"\\{APP_NAME}\\Test\\"
PREFIX = "Booking - "
DAY_TAGS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def pwsh() -> str:
    found = shutil.which("pwsh")
    if found:
        return found
    default = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PowerShell" / "7" / "pwsh.exe"
    if default.exists():
        return str(default)
    # setup.cmd puts a private copy here on PCs without winget.
    private = Path(os.environ.get("LOCALAPPDATA", "")) / APP_NAME / "pwsh" / "pwsh.exe"
    if private.exists():
        return str(private)
    raise RuntimeError("PowerShell 7 (pwsh) isn't installed. Run setup.cmd again.")


def run_ps(script: str, stdin: str = "", timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run([pwsh(), "-NoProfile", "-NonInteractive", "-Command", script],
                          input=stdin, capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def task_name(booking_name: str, part: PartKey | str = PartKey.MAIN) -> str:
    return PREFIX + re.sub(r'[\\/:*?"<>|]', "-", booking_name).strip() + PartKey(part).task_suffix


def python_for_tasks() -> str:
    """pythonw.exe next to the running interpreter, so no console window pops up."""
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def run_args(booking_name: str, part: PartKey | str = PartKey.MAIN) -> str:
    args = ["-m", "wacbooker"]
    if os.environ.get("WACB_HOME"):
        args += ["--home", os.environ["WACB_HOME"]]
    args += ["run", "--booking", booking_name]
    if part != PartKey.MAIN:
        args += ["--part", part]
    return subprocess.list2cmdline(args)


def _local(dt: datetime) -> datetime:
    return dt.astimezone()  # PC local time


@dataclass
class Plan:
    name: str            # task name
    booking: str
    xml: str
    next_run: datetime | None
    enabled: bool


def build_xml(b: Booking, run_at: datetime, logon: str, now: datetime | None = None,
              command: str | None = None, arguments: str | None = None,
              extra: list[datetime] | None = None) -> str:
    """Task XML. `logon` is 'InteractiveToken' or 'Password'. __USER__ is filled
    in by PowerShell with the current Windows account. `extra`: one-time triggers on
    top of a weekly one (the daylight-saving weeks)."""
    now = now or datetime.now().astimezone()
    start = _local(run_at)
    if b.day is not None:
        trig = (f"<CalendarTrigger><StartBoundary>{start:%Y-%m-%dT%H:%M:%S}</StartBoundary>"
                f"<Enabled>true</Enabled><ScheduleByWeek><DaysOfWeek><{DAY_TAGS[start.weekday()]} />"
                f"</DaysOfWeek><WeeksInterval>1</WeeksInterval></ScheduleByWeek></CalendarTrigger>")
        trig += "".join(f"<TimeTrigger><StartBoundary>{_local(x):%Y-%m-%dT%H:%M:%S}</StartBoundary>"
                        f"<Enabled>true</Enabled></TimeTrigger>" for x in (extra or []))
    else:
        if start < now:
            start = now + timedelta(minutes=1)
        trig = (f"<TimeTrigger><StartBoundary>{start:%Y-%m-%dT%H:%M:%S}</StartBoundary>"
                f"<Enabled>true</Enabled></TimeTrigger>")
    desc = escape(f"{APP_NAME}: {b.name}. {b.describe()}. Change it in the {APP_NAME} menu.")
    cmd = escape(command or python_for_tasks())
    args = escape(arguments or run_args(b.name))
    workdir = escape(str(paths.home()))
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Author>{APP_NAME}</Author><Description>{desc}</Description></RegistrationInfo>
  <Triggers>{trig}</Triggers>
  <Principals><Principal id="Author"><UserId>__USER__</UserId><LogonType>{logon}</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>{'true' if b.active else 'false'}</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>true</WakeToRun>
    <ExecutionTimeLimit>PT3H</ExecutionTimeLimit>
    <Priority>5</Priority>
  </Settings>
  <Actions Context="Author"><Exec><Command>{cmd}</Command><Arguments>{args}</Arguments><WorkingDirectory>{workdir}</WorkingDirectory></Exec></Actions>
</Task>
"""


def plan(cfg: Config, logon: str, now: datetime | None = None) -> list[Plan]:
    """The tasks the config needs. Bookings with no future window get none."""
    now_c = (now or clubtime.now_central()).astimezone(clubtime.CENTRAL)
    out = []
    for b in cfg.bookings:
        for p in b.parts:  # a singles booking split at Prime Time has two runs
            nxt = b.next_runs(now_c - clubtime.LATE_OK, 1, p.key)
            if not nxt:
                continue
            run_at, extra = nxt[0].run_at, []
            if b.day is not None:
                run_at, extra = weekly_times(b.next_runs(now_c - clubtime.LATE_OK, DST_WEEKS, p.key))
            xml = build_xml(b, run_at, logon, now=now, arguments=run_args(b.name, p.key), extra=extra)
            out.append(Plan(task_name(b.name, p.key), b.name, xml, min([run_at] + extra), b.active))
    return out


DST_WEEKS = 106  # two years of weekly runs: the extra daylight-saving triggers reach this far


def weekly_times(runs: list[clubtime.Occurrence]) -> tuple[datetime, list[datetime]]:
    """(first run of the weekly trigger, extra one-time runs). The weekly trigger is at
    the usual PC clock time; a week whose run comes earlier on the clock (W moved by
    daylight saving) gets a trigger of its own. A week whose run comes later needs none:
    the weekly trigger starts it early and it waits."""
    local = [_local(o.run_at) for o in runs]
    clock = Counter(t.hour * 60 + t.minute for t in local).most_common(1)[0][0]

    def off(t: datetime) -> int:  # minutes this run is past the usual clock time, within +-12 h
        return (t.hour * 60 + t.minute - clock + 720) % 1440 - 720
    # the weekly trigger's first firing: the first run moved to the usual clock time
    # (wall-clock arithmetic on purpose: the trigger is a wall-clock time)
    first = (local[0].replace(tzinfo=None, second=0, microsecond=0)
             - timedelta(minutes=off(local[0]))).astimezone()
    return first, [t for t in local if off(t) < 0]


REGISTER_PS = r"""
$ErrorActionPreference = 'Stop'
$in = [Console]::In.ReadToEnd() | ConvertFrom-Json
$folder = $in.folder
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$out = @()
foreach ($t in $in.tasks) {
  $xml = $t.xml.Replace('__USER__', [System.Security.SecurityElement]::Escape($me))
  try {
    if ($in.password) {
      Register-ScheduledTask -TaskPath $folder -TaskName $t.name -Xml $xml -User $me -Password $in.password -Force | Out-Null
    } else {
      Register-ScheduledTask -TaskPath $folder -TaskName $t.name -Xml $xml -Force | Out-Null
    }
    $out += @{ name = $t.name; ok = $true }
  } catch {
    $out += @{ name = $t.name; ok = $false; error = $_.Exception.Message }
  }
}
$keep = @($in.tasks | ForEach-Object { $_.name })
$removed = @()
if ($in.prune) {
  Get-ScheduledTask -TaskPath $folder -ErrorAction SilentlyContinue |
    Where-Object { $_.TaskPath -eq $folder -and $keep -notcontains $_.TaskName } |
    ForEach-Object { Unregister-ScheduledTask -TaskPath $folder -TaskName $_.TaskName -Confirm:$false; $removed += $_.TaskName }
}
@{ results = $out; removed = $removed; user = $me } | ConvertTo-Json -Depth 4 -Compress
"""


@dataclass
class SyncResult:
    ok: bool
    logon: str
    registered: list[str]
    removed: list[str]
    errors: list[str]
    note: str = ""


def _register(plans: list[Plan], password: str | None, folder: str, prune: bool) -> dict:
    payload = json.dumps({"folder": folder, "prune": prune, "password": password or "",
                          "tasks": [{"name": p.name, "xml": p.xml} for p in plans]})
    r = run_ps(REGISTER_PS, stdin=payload)
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f"Task Scheduler update failed: {(r.stderr or r.stdout).strip()[:300]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


LAUNCH_TASK = "Launch check"

LAUNCH_PS = r"""
$ErrorActionPreference = 'Stop'
$in = [Console]::In.ReadToEnd() | ConvertFrom-Json
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$xml = $in.xml.Replace('__USER__', [System.Security.SecurityElement]::Escape($me))
$ran = $false; $rc = -1; $err = ''
try {
  Register-ScheduledTask -TaskPath $in.folder -TaskName $in.name -Xml $xml -User $me -Password $in.password -Force | Out-Null
  Start-ScheduledTask -TaskPath $in.folder -TaskName $in.name
  $deadline = (Get-Date).AddSeconds([int]$in.wait)
  while ((Get-Date) -lt $deadline) {
    if (Test-Path -LiteralPath $in.out) { Start-Sleep -Milliseconds 500; break }
    Start-Sleep -Milliseconds 500
  }
  $i = Get-ScheduledTaskInfo -TaskPath $in.folder -TaskName $in.name
  $ran = [bool]($i.LastRunTime -and $i.LastRunTime.Year -gt 2000)
  $rc = $i.LastTaskResult
} catch { $err = $_.Exception.Message }
finally { Unregister-ScheduledTask -TaskPath $in.folder -TaskName $in.name -Confirm:$false -ErrorAction SilentlyContinue }
@{ ran = $ran; result = $rc; error = $err } | ConvertTo-Json -Compress
"""


def launch_out() -> Path:
    return paths.home() / "launch-check.json"


def _launch_xml(out: Path) -> str:
    """A run-on-demand "Password" task that runs `selftest --out <out>`."""
    args = (["-m", "wacbooker"] + (["--home", os.environ["WACB_HOME"]] if os.environ.get("WACB_HOME") else [])
            + ["selftest", "--out", str(out)])
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Author>{APP_NAME}</Author><Description>{APP_NAME}: checks that Windows can start a booking while you're signed out. Removed straight away.</Description></RegistrationInfo>
  <Principals><Principal id="Author"><UserId>__USER__</UserId><LogonType>Password</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <ExecutionTimeLimit>PT5M</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(python_for_tasks())}</Command><Arguments>{escape(subprocess.list2cmdline(args))}</Arguments><WorkingDirectory>{escape(str(paths.home()))}</WorkingDirectory></Exec></Actions>
</Task>
"""


def launch_check(password: str, out: Path | None = None, wait: int = 60) -> tuple[bool, str]:
    """Start a throwaway signed-out task that runs `selftest`, and confirm it really ran
    and could read the saved club passwords. Registering a "Password" task succeeds even
    on PCs where Windows then refuses to start it (Credential Guard with a Microsoft
    account, or no "log on as a batch job" right): the task just stays at 0x41303, "has
    not yet run". Returns (ok, reason)."""
    out = Path(out or launch_out())
    try:
        out.unlink(missing_ok=True)
    except OSError:
        pass
    payload = json.dumps({"folder": TEST_FOLDER, "name": LAUNCH_TASK, "xml": _launch_xml(out),
                          "password": password, "out": str(out), "wait": wait})
    try:
        r = run_ps(LAUNCH_PS, stdin=payload, timeout=wait + 60)
        info = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
    except Exception as e:  # noqa: BLE001
        return False, f"the test task couldn't be checked ({type(e).__name__}: {str(e)[:120]})"
    rc = info.get("result")
    rc_s = f"0x{int(rc) & 0xFFFFFFFF:X}" if isinstance(rc, int) and rc >= 0 else "no result"
    if info.get("error"):
        return False, f"the test task couldn't start: {str(info['error'])[:160]}"
    if not out.exists():
        return False, (f"Windows didn't start the test task ({rc_s}); this PC doesn't let tasks "
                       "sign in with a stored password")
    try:
        rep = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rep = {}
    finally:
        try:
            out.unlink(missing_ok=True)
        except OSError:
            pass
    reach = rep.get("passwords_reachable") or {}
    if reach and not all(reach.values()):
        return False, "the test task ran but couldn't read the saved club passwords in Credential Manager"
    return True, "a test task started while signed out and read the saved passwords"


def sync(cfg: Config, windows_password: str | None = None, folder: str = FOLDER,
         now: datetime | None = None) -> SyncResult:
    """Make the tasks in `folder` match the config exactly. Signed-out ("Password") tasks
    are kept only once a real test task has started that way (see launch_check)."""
    signed_out = cfg.run_signed_out and bool(windows_password)
    logon = "Password" if signed_out else "InteractiveToken"
    plans = plan(cfg, logon, now)
    res = _register(plans, windows_password if signed_out else None, folder, prune=True)
    errors = [f"{x['name']}: {x.get('error', '')}" for x in res["results"] if not x.get("ok")]
    note = ""
    if signed_out and not errors:
        launched, why = launch_check(windows_password)
        if not launched:
            errors = [f"launch check: {why}"]
    if signed_out and errors:
        # Typical on work PCs: storing passwords for tasks is blocked by policy, the
        # password was wrong, or Windows saves the task but won't start it.
        # Fall back to "signed in, screen can be locked".
        note = ("Windows won't run these tasks while you're signed out "
                f"({errors[0].split(': ', 1)[-1][:200]}). They'll run while you're signed in "
                "(the screen can be locked), so leave the PC on and signed in.")
        plans = plan(cfg, "InteractiveToken", now)
        res = _register(plans, None, folder, prune=True)
        logon = "InteractiveToken"
        errors = [f"{x['name']}: {x.get('error', '')}" for x in res["results"] if not x.get("ok")]
    elif cfg.run_signed_out and not windows_password:
        note = "Signed-out runs need your Windows password; these tasks run while you're signed in."
    return SyncResult(not errors, logon, [x["name"] for x in res["results"] if x.get("ok")],
                      list(res.get("removed") or []), errors, note)


def refresh(cfg: Config, have_config: bool, folder: str = FOLDER) -> tuple[bool, str]:
    """Rebuild the tasks after an install, so new start times and the daylight-saving
    triggers take effect without a settings save. Tasks that run signed out need the
    Windows password to re-save, so those are left alone. (ok, message)"""
    if not have_config:
        return True, "No bookings yet; no tasks to refresh."
    if not cfg.ok:
        return False, "bookings.yaml has a problem, so the tasks weren't refreshed: " + "; ".join(cfg.errors)[:300]
    try:
        current = status(folder)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read the scheduled tasks ({str(e)[:160]})"
    if any(t.get("logon") == "Password" for t in current):
        return True, ("The tasks run while signed out, which needs your Windows password to re-save. "
                      "Open the app and press Save once to refresh them.")
    r = sync(cfg, None, folder)
    if not r.ok:
        return False, "refreshing the tasks failed: " + "; ".join(r.errors)[:300]
    return True, f"Scheduled tasks refreshed ({len(r.registered)})."


STATUS_PS = r"""
$folder = [Console]::In.ReadToEnd().Trim()
$rows = @(Get-ScheduledTask -TaskPath $folder -ErrorAction SilentlyContinue | Where-Object { $_.TaskPath -eq $folder } | ForEach-Object {
  $i = $_ | Get-ScheduledTaskInfo
  @{ name = $_.TaskName; state = "$($_.State)"; logon = "$($_.Principal.LogonType)"; wake = $_.Settings.WakeToRun;
     next = if ($i.NextRunTime) { $i.NextRunTime.ToString('o') } else { '' };
     last = if ($i.LastRunTime -and $i.LastRunTime.Year -gt 2000) { $i.LastRunTime.ToString('o') } else { '' };
     result = $i.LastTaskResult }
})
ConvertTo-Json -InputObject $rows -Depth 3 -Compress
"""


def status(folder: str = FOLDER) -> list[dict]:
    r = run_ps(STATUS_PS, stdin=folder)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[:300])
    text = r.stdout.strip()
    return json.loads(text) if text else []


REMOVE_PS = r"""
$folder = [Console]::In.ReadToEnd().Trim()
Get-ScheduledTask -TaskPath $folder -ErrorAction SilentlyContinue | Where-Object { $_.TaskPath -eq $folder } |
  Unregister-ScheduledTask -Confirm:$false
"""


def remove_all(folder: str = FOLDER) -> None:
    run_ps(REMOVE_PS, stdin=folder)


# ---------------------------------------------------------------- wake timers

def wake_timers_on() -> bool | None:
    try:
        r = subprocess.run(["powercfg", "/q", "SCHEME_CURRENT", "SUB_SLEEP", "RTCWAKE"],
                           capture_output=True, text=True, timeout=30)
    except OSError:
        return None
    vals = re.findall(r"Current AC Power Setting Index:\s*0x([0-9a-f]+)", r.stdout, re.I)
    if not vals:
        return None
    return int(vals[0], 16) != 0


@functools.lru_cache(maxsize=1)
def credential_guard_running() -> bool | None:
    """Is Windows Credential Guard running? With it, Windows saves tasks that run while signed
    out but never starts them. None if Windows wouldn't say. Asked once per app session."""
    script = ("$g = Get-CimInstance -Namespace root\\Microsoft\\Windows\\DeviceGuard -ClassName Win32_DeviceGuard "
              "-ErrorAction Stop; [bool]($g.SecurityServicesRunning -contains 1)")
    try:
        r = run_ps(script, timeout=30)
    except Exception:  # noqa: BLE001 -- no PowerShell, a timeout: unknown
        return None
    out = (r.stdout or "").strip().splitlines()
    if r.returncode != 0 or not out:
        return None
    return {"true": True, "false": False}.get(out[-1].strip().lower())


def _wake_timer_values() -> tuple[int, int] | None:
    """(AC, DC) RTCWAKE setting indexes of the current power plan, or None."""
    try:
        r = subprocess.run(["powercfg", "/q", "SCHEME_CURRENT", "SUB_SLEEP", "RTCWAKE"],
                           capture_output=True, text=True, timeout=30)
    except OSError:
        return None
    ac = re.findall(r"Current AC Power Setting Index:\s*0x([0-9a-f]+)", r.stdout, re.I)
    dc = re.findall(r"Current DC Power Setting Index:\s*0x([0-9a-f]+)", r.stdout, re.I)
    if not ac or not dc:
        return None
    return int(ac[0], 16), int(dc[0], 16)


def enable_wake_timers() -> tuple[bool, str]:
    before = _wake_timer_values()
    if before is not None:
        paths.note_install("wake_timers_before", {"ac": before[0], "dc": before[1]}, only_if_missing=True)
    cmds = [["powercfg", "/setacvalueindex", "SCHEME_CURRENT", "SUB_SLEEP", "RTCWAKE", "1"],
            ["powercfg", "/setdcvalueindex", "SCHEME_CURRENT", "SUB_SLEEP", "RTCWAKE", "1"],
            ["powercfg", "/setactive", "SCHEME_CURRENT"]]
    for c in cmds:
        r = subprocess.run(c, capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            return False, (r.stderr or r.stdout).strip()[:200] or "powercfg refused"
    return bool(wake_timers_on()), "wake timers are on for the current power plan"
