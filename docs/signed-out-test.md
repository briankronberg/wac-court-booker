# Test plan: bookings that run while you're signed out

What's being tested: with **Settings → Run while you're signed out** turned on, the app stores your Windows password with its scheduled tasks (logon type "Password"). A booking can then run with nobody signed in to Windows. The run has to:
- reach Windows Credential Manager for the club password;
- start the hidden browser without a desktop;
- book;
- record what happened.

You'll see the result after you sign back in.

There are two parts. Part 1 books nothing and takes about 20 minutes. Part 2 makes one real booking and cancels it, so run it only when you're happy to.

Signing out is different from locking the screen. With the setting off, bookings already run while the screen is locked. This test is for being fully signed out, for example after choosing **Sign out**, or after Windows restarts for an update and nobody signs back in.

## Before you start

- The PC must stay on, or asleep with wake timers on. It must not be shut down.
- Work PCs sometimes block saving a password with a task. If so, the app says it can't and keeps tasks running "while you're signed in". Part 1 shows this early.
- Some PCs save the task but never start it. This happens with Windows 11 Credential Guard and a Microsoft-account sign-in, and it's what happened on the author's PC on the first production run. The task stays at "has not yet run" (0x41303) and writes nothing to the log. Since 0.7.1, turning on signed-out runs starts a quick test task first. If Windows won't run it, the app keeps your bookings running while you're signed in and says why.
- Note the time on the PC's clock. All times below are on that clock.

## Part 1: a signed-out check that books nothing

This runs the app's read-only **test login** and **clock check** from a one-time task while you're signed out. Nothing is booked.

1. Open **PowerShell 7** (not as administrator) and paste this. It asks for your Windows password in a normal Windows prompt and stores it only with this one task, the way the app does. Nothing is written to a file.

   ```powershell
   $cred = Get-Credential -UserName "$env:USERDOMAIN\$env:USERNAME" -Message "Your Windows password, stored with this one test task"
   $exe  = "$env:LOCALAPPDATA\WAC Court Booker\venv\Scripts\wac-booker.exe"
   $out  = "$env:LOCALAPPDATA\WAC Court Booker\logs\signed-out-check.txt"
   $act  = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"`"$exe`" test-login & `"$exe`" clock`" > `"$out`" 2>&1"
   $when = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(10)
   $set  = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
   Register-ScheduledTask -TaskPath '\WAC Court Booker\Test\' -TaskName 'Signed-out check' -Action $act -Trigger $when -Settings $set -User $cred.UserName -Password $cred.GetNetworkCredential().Password -RunLevel Limited | Out-Null
   Remove-Variable cred
   "Registered. It runs at $((Get-Date).AddMinutes(10).ToString('h:mm tt')). Sign out now (Start > your name > Sign out)."
   ```

   If it says the password can't be stored, your PC blocks signed-out runs. Stop here; bookings still run while you're signed in (screen locked is fine).
2. **Sign out of Windows** (not just lock). Wait at least 15 minutes.
3. Sign back in and look at the result:

   ```powershell
   Get-Content "$env:LOCALAPPDATA\WAC Court Booker\logs\signed-out-check.txt"
   ```

   **Pass:** it says "Signed in to the club site as …" and gives the PC clock's offset.
   **Fail:** it says it couldn't read the password, the browser didn't start, or the file is missing. In that case, send me the file and `logs\wac-booker.log`.
4. Remove the test task and its output:

   ```powershell
   Unregister-ScheduledTask -TaskPath '\WAC Court Booker\Test\' -TaskName 'Signed-out check' -Confirm:$false
   Remove-Item "$env:LOCALAPPDATA\WAC Court Booker\logs\signed-out-check.txt"
   ```

## Part 2: a real booking while signed out (books and cancels one court)

This uses the app as you normally would. Run it only when you're happy for one real booking to be made and then cancelled. Pick a quiet one-off time far enough ahead that cancelling is free.

1. In **Settings**, set **Run while you're signed out** to **Yes**. When the app asks, type your Windows password into its prompt. The app passes it straight to Task Scheduler and doesn't keep it.
2. Add a **one-off** booking:
   - Singles with someone you know.
   - A quiet weekday time a little more than a week ahead, so it opens for booking in an hour or two. **See Available Courts** shows which times are free.
   - Avoid Prime Time.

   Note when **My bookings** says "The app books it …" (that's the window) and "Have the PC on by …".
3. Check the task really runs signed out:

   ```powershell
   Get-ScheduledTask -TaskPath '\WAC Court Booker\' | Select-Object TaskName, @{n='Logon';e={$_.Principal.LogonType}}
   ```

   The booking's task should show **Password**.
4. **Sign out of Windows** before the "Have the PC on by" time. Stay signed out until at least 10 minutes after the window.
5. Sign back in and check two places:
   - **What happened** shows "Booked: Ct …" for that time.
   - **My reservations** lists it.
6. Cancel it in **My reservations**. It's more than 24 hours away, so there's no fee. Then remove the one-off booking, or leave it: it has passed and won't run again.
7. If you want, set **Run while you're signed out** back to **No**.

**Pass:** the booking was made with nobody signed in, and **What happened** recorded it.
**Fail:** **What happened** says it couldn't read the password or start the browser, or nothing is recorded for that time. In that case, send me `logs\wac-booker.log`.
