# Changelog

## 0.7.11

- **What happened says who each run was for.** When logins book together, each row now names the login and the partners it booked with, for example "Pat with Sam Ortiz" on one court and "Jo with Kim Park" on the other. A row about the whole booking (skipped or missed) names every login. Before, every row showed only the booking's name, which mentions just the first login's partner.

## 0.7.10

- **Credential Guard is detected.** On a PC with Windows Credential Guard turned on (common with a Microsoft-account sign-in), Windows saves tasks that run while you're signed out but never starts them. The app now spots this: **Run while signed out** is greyed out, with a note saying why. Your bookings run while you're signed in instead (the screen can be locked), and the app never asks for your Windows password there.

## 0.7.9

- **Book Now and the scheduled runs book the same way.** One login or several, booked by its task or with Book Now, a part now goes through the same steps. What you'll notice:
  - If the browser won't start, the run says **Not booked** (book on the club site) for every login. Logins booking together used to get "Check your bookings".
  - Notifications for logins booking together say which part they're about, like a single login's: "(Prime Time part)" or "(second session)".
  - With Book Now, the Prime Time part says why it stopped when the first part didn't book. When logins book together, it goes ahead if any of them got a first part, as the scheduled run does.
  - With Book Now, a second session tries the court each login got for the first part, and only those courts. If its booking window isn't open yet and its own task books it later, that task now knows the court Book Now got.
  - Book Now's notifications say which part they're about, like the scheduled ones.
- **Settings save the same way from the menu and the app's page.** If Windows refuses the password for signed-out runs, the menu now forgets it and asks again next time, as the page already did. Turning signed-out runs on or off asks for the password again.
- **Code reorganised, no change in what it does:** the run history, the club-site sessions and the parts of a booking each have one home.

## 0.7.8

- **No wrong "PC was off" notice in the spring daylight-saving week.** If that week's early run stopped because a login had no saved password, the weekly task that fires an hour later didn't see it and said the PC was off. It now sees the earlier run and stays quiet.
- **Code reorganised, no change in what it does.** The three largest files are split into smaller ones, and the booking settings are read by one small helper each.
- **Tidy-ups:** a safer way of removing scheduled tasks, one calendar tooltip escaped like the rest, current design notes, and a SECURITY.md that says how to report a problem privately.

## 0.7.7

- **Installing a new version updates the scheduled tasks.** Until now the tasks kept their old start times until you saved something in the app, so after 0.7.6 they still started at 3:45, 4:45 and 6:15 AM. Setup now re-saves them, which also renews the daylight-saving triggers each time you update. Tasks set to run while signed out need your Windows password to re-save, so setup leaves those alone and says to press Save in the app.
## 0.7.6

- **Booking tasks start 15 minutes before the window, not 75.** For a 7:00 AM Saturday court that's 5:45 AM instead of 4:45 AM, and the guard slot and second session move up the same way. The extra hour was there for the one week each spring when daylight saving moves the window an hour earlier on the clock. Each task now gets its own one-time trigger for that week, worked out two years ahead. Next time is 3/13/2027.
## 0.7.5

- **What happened shows the guard slot in the right order.** The guard slot was always cancelled after its court was booked (on 12/12: Ct 6 booked at 6:00:34, guard cancelled at 6:00:44). But the cancel was saved a moment before the booking, so the page listed it as if it came first. The cancel is now shown only on the end of the booking's own line. A guard slot the safety check cancels on its own still gets its own line.
- **Fresh page loads at the window go back to back.** While waiting for the club to open a time, the app reloads the page over and over. Between reloads it sat idle until the next whole second, about half a second per reload. It no longer does.
- **The log says which login each line is for** when two logins book together, and leaves out the many "not open yet" lines that checked nothing.
## 0.7.4

- **Clear on What happened.** Hides every run so far from the page, so you only see new ones. Nothing changes on the club site. The full log and the app's run history are kept, and **Show them** brings the cleared runs back.

## 0.7.3

- **My reservations shows who booked each reservation.** It shows the person's name instead of "FAMILY", and **Include family members** is now on by default.
- **Cancel works for reservations a family member booked.** The club lets only the person who booked a reservation cancel it, even if you're one of the players. The app now finds out who booked each one. If that person's login is in the app, Cancel signs in as them. If it isn't, the app says who has to cancel it instead of offering a Cancel that the club would refuse.

## 0.7.2

- **Fix: a guard slot (blocker) could be lost because one sign-in didn't work.** If the club's sign-in page came up wrong once, the guard run gave up on that login. Bookings already retried in this case. The guard run, and its check that cancels a leftover guard slot, now try again 5 and then 10 seconds later, the same way bookings do. A wrong password still isn't retried.

## 0.7.1

- **Fix: bookings set to run while you're signed out could silently never run.** On some PCs, Windows saves a signed-out task but then won't start it. This happens on Windows 11 with Credential Guard and a Microsoft account, and under some work policies. Nothing happened at booking time and nothing was reported. When you choose signed-out runs, the app now starts a quick test task that way first. If Windows won't run it, your bookings are set to run while you're signed in instead (the screen can be locked), and the app tells you why.
- The guard-slot (blocker) run now emails you when it can't book a guard slot, for example when no court is free before your booking. You hear about it before the main window.

## 0.7.0

- **Uninstall.** WAC Court Booker now appears in Windows **Settings → Apps**, where **Uninstall** removes:
  - its scheduled tasks;
  - its saved passwords;
  - its shortcuts;
  - its folder (the app, its browser, your bookings and history).

  It puts the wake-timer setting back the way it was. It also removes Python and PowerShell 7 if setup installed them. If they were on the PC already, they stay. **uninstall.cmd** in the release folder does the same.

## 0.6.5

- **Fix:** setup could point the shortcuts' tennis-ball icon at the wrong copy of the app when it was started from a folder holding the app's source files. It now always uses the installed app's icon.

## 0.6.4

- The desktop and Start-menu shortcuts now show the app's tennis ball. Run setup.cmd again (or press **Put one on my desktop** in Settings) to update an existing shortcut.
- Setup no longer shows a long warning about `wacbooker.web` while it installs the app. Nothing changes in how the app works.

## 0.6.3

- **Fix:** when two logins book together and the club site hiccups for one of them while getting ready, that login gave up without saying why instead of trying again. It now tries again on its own court.

## 0.6.2

- **Fix:** on dates with a one-digit month or day (like 12/4), the app didn't recognise your own reservations in the club's list, which writes such dates without a leading zero. The guard court wasn't cancelled after your booking, the 2-a-day check missed reservations you already had, and the check after an unanswered press could miss a booking. All three now read the club's dates correctly.

## 0.6.1

- **Fix:** a booking's second session ("Play again right after") and its guard court ("Protect the start time") never booked: their scheduled runs stopped straight away. Updating is enough: the scheduled tasks stay as they are.

## 0.6.0

- **Book for another login at the same time.** A booking can add another login (for example your partner's) with its own partners. When the booking opens, both book at the same moment, each in its own browser, on different courts, side by side when the club has them.
- **Play again right after.** A booking can add a second session (30, 60 or 90 minutes) that starts when the first ends. It's booked at its own opening time, on the same court if it's free.
- **Protect the start time.** A booking can book a short guard court just before your time, on the court you want, so nobody can book a longer time that runs into yours. The app cancels it as soon as your own booking is settled (it's a week away, so that's free).
- **Email after each booking (optional).** Set it up in **Settings**: an address, and your mail account's app password (kept in Windows Credential Manager). Each booking run then sends one short email saying how it went. **Send test email** checks it.
- **Faster at the opening moment.** The app sets its timing by the club site's own clock just before the booking opens. It then reloads the booking page again and again and presses the moment the club opens it. In the author's earlier system, that's how every successful booking was won.
- **Late starts still book.** If the PC wakes up late, the app still books whatever is open, up to 20 minutes after the booking opened (it used to give up after 4).
- **Fix:** two bookings running at the same time in Edge or Chrome no longer get in each other's way.

## 0.5.1

- **Reset** on the booking form, next to **Cancel**: clears every field back to the start. When you're changing a saved booking, it puts the fields back to how the booking was saved.

## 0.5.0

- **Book Now.** A new button next to **Save booking** books straight away when the club is already taking bookings for that time (from a week ahead, or a day ahead in Prime Time). It's greyed out until everything is chosen and the time is open, and the note above the buttons says when it opens. It asks you to confirm first. For a weekly booking it books the soonest such day if that's open, and **Save booking** still books every week after that.
- One-off dates can now be any day from today. **Save booking** is greyed out for a date the club has already opened, since there's nothing left to schedule.
- **See Available Courts** is there for weekly bookings too (it opens on the booking's next date).

## 0.4.3

- **Name the people booking courts.** In **See Available Courts**, press a booked court and type who it is. From then on the calendar shows that person's first initial and full last name on every booking of theirs, on any day. Names are kept on this PC only, and must fit the club's short form (for "Smi, A.", a first name starting with A and a last name starting with Smi), which catches typos. Leave the name empty to forget it.

## 0.4.2

- **See Available Courts shows who booked each court.** Instead of "Booked", a booked half hour shows the booker as a first initial and last name. The club gives only the first few letters of the last name, so you, your buddies and your family show in full and anyone else shows as the club gives it, such as "A. Smi…". Point at a cell for its full text.

## 0.4.1

- **A day you've already filled is caught.** The club allows 2 reservations per login per day and won't take one that overlaps your own. The club site turns such a booking away without saying why, so the app used to keep trying and end with a vague "didn't accept in time". Now a booking checks your reservations for that day first and, if the day is full or the time clashes, stops and says so. **Validate booking** warns about it too, and the menu's test booking skips such days.
- **Fix: after a cancel,** the app showed "The club site said: Do you want to cancel the service?", which was the club's question, not its answer. It now just says the reservation was cancelled.

## 0.4.0

- **Ball machines.** A booking can now be a ball machine instead of singles or doubles: the **Genie** (works with its phone app), the **regular** one, or **either** (Genie first). The app books the machine and a court that takes it (2, 3, 8, 9 or 10) together, at the time the booking opens; Prime Time ball machines book 24 hours ahead, like singles. **See Available Courts** shows each machine's free times and **Validate booking** checks the machine too.
- **My reservations.** A new page lists what's booked on the club site for the next 30 days (or dates you pick), optionally with your family members' reservations, and cancels one after asking. It warns when a cancel is inside 24 hours, when the club charges a fee. Cancels show in **What happened** and as a notification.
- A ball machine booking goes straight through the club's own booking request, instead of clicking through the club's machine, then time, then court pages.

## 0.3.2

- **Fix: the calendar showed the wrong day.** Opening it again for another date reused the window and kept the old day. It now follows the date you pick, and also has its own date box.
- **Fix: courts 8, 9 and 10 in the calendar.** Availability now comes straight from the club's own data for all 8 courts, the same data its court sheet is drawn from, instead of reading the sheet's list 15 rows at a time.
- **Much faster.** The calendar and the court check read a whole day in one request: a few seconds the first time (signing in), about a second after that.
- The calendar says why a court is taken (**Booked** by a member, or **Blocked** for a lesson, league, event or closing), shows when each ball machine is free, and greys out times already past. Press an open court to use that date, time and court in your booking.
- **Calendar view** is now **See Available Courts**, and opens on today if you haven't picked a date.
- **Are courts open?** is now **Validate booking**, next to **Save booking**. It also works for weekly bookings (it checks the next date).

## 0.3.1

- **Fix: courts 8, 9 and 10 were never seen.** The club's court sheet opens with only courts 2-6 selected, and the app read it as it opened. Every booking, the court check and the calendar missed courts 8-10 (a booking with "any other court" never got one of them). The app now selects every court before it reads the sheet, which also shows the 5:00 and 5:30 AM times on those courts.
- Calendar view: taken half hours now say "Taken" in a solid block, so they can't be mistaken for free courts.
- **A first install always puts the WAC Court Booker shortcut on the desktop** (it didn't when setup ran without anyone to answer its question). Setup no longer asks. Updates refresh the shortcut if it's there and don't bring it back if you deleted it; **Settings → Desktop shortcut** makes it again. `setup.cmd -DesktopShortcut No` installs without one.

## 0.3.0

- **Court availability for one-off bookings.** Next to **Just once**:
  - **Are courts open?** reads the club's court sheet and says which courts are free at your date and time right now (and for shorter lengths if you allow them), and whether your first-choice court is one of them.
  - **Calendar view** opens a window with all 8 courts for the day, half hour by half hour: open, taken, Prime Time marked, your time outlined. It has Refresh, Day before and Day after.
  - Both only read the court sheet; nothing goes in your cart.
- **Fix: family members weren't found** when one of them already had 2 reservations on the day the app looked at. The club site then shows that person's row without a member checkbox, and the app skipped the row. It now reads every row.

## 0.2.0

- **A window instead of the text menu.** The Start-menu and desktop shortcuts open the app in its own window, with three pages: My bookings, What happened and Settings. Booking a court is one form of big buttons (singles or doubles, names to click, day, time, length, courts in order). It reads the booking back in plain words before you save. Each booking has Change, Skip a week, Pause and Remove.
- **First run:** after setup, the window walks through signing in to the club, getting the PC ready (wake timers, clock, signed-out runs), finding family members and booking the first court.
- **Updates:** the window checks GitHub for a newer release each time it opens, and on **Check for updates**. When there is one, it shows the download link and the steps.
- Club-site checks (test sign-in, buddy list, family, court sheet, test booking) show their progress in the window. The test booking's questions are Yes/No buttons.
- The window is a page served only to this PC (127.0.0.1) and locked with a random key. It stops a few minutes after you close it, and setup closes it before updating.
- `wac-booker menu` still opens the text menu.
- **Settings → Desktop shortcut** puts a shortcut to the window on the desktop, or makes it again (for example if an old one opens the text menu).
- **Prime Time** (Monday-Friday 9:00-10:30 AM, Monday-Thursday 5:00-8:00 PM), where the club opens singles courts only 24 hours ahead:
  - Singles entirely in Prime Time are now booked 24 hours ahead instead of a week ahead. Doubles are unchanged.
  - Singles that run into or out of Prime Time are booked in two parts: the regular hours a week ahead, then the Prime Time part 24 hours ahead on the same court if it's free (only if the first part was booked). Each part counts toward the 2 reservations a day.
  - The booking form warns when a singles time touches Prime Time and offers nearby times that stay on one side. Each booking card says how Prime Time affects it.
- My bookings explains the booking limits and lists the Prime Time hours.
- About shows who made the app, with links to its GitHub page and the WAC Tennis FAQ.
- Sandbox test: the desktop-shortcut checks are gone; it checks the page server instead.

## 0.1.8

- **Desktop shortcut:** setup asks once whether to put a WAC Court Booker shortcut on the desktop as well as in the Start menu. The answer is remembered, so updates don't ask again, and an existing desktop shortcut is refreshed. `setup.cmd -DesktopShortcut Yes|No` answers without asking.
- DESIGN.md is in the download again.

## 0.1.7

- The release zip holds only what a user needs: README.md, setup.cmd, setup.ps1, get-pwsh.ps1, pyproject.toml and the app. Tests, design notes, this changelog and developer docs stay in the repo (`.gitattributes` export-ignore).
- README covers only installing and using the app. Developer notes (unit tests, the Windows Sandbox test, releasing) are in DEVELOPMENT.md. The second-PC test checklist is removed.

## 0.1.6

- Menu 1 says how often a booking runs: "Next runs, every week until you remove or pause it" for a weekly booking, or "Runs once" for a one-off. The two runs listed are only the next ones.

## 0.1.5

- **Clearer layout for menu 1 (Show my bookings):** each booking says what it books ("Every Tuesday, 6:00 to 6:30 AM, singles with ..."), its courts in order and its login. Under "Next runs (courts open 1 week + 1 hour ahead)", each line pairs the moment the app books with the court time it books, and when the PC must be on. That time shows its date when it falls on the day before. The task line says "Scheduled task".

## 0.1.4

- **Fix: reading family members found nobody.** Each member row on the participants page starts with a cell that holds only a checkbox. The reader took that empty cell as the name and skipped every row. It now reads the cells that have text, on rows with a member checkbox. If it still finds nothing, it logs the table's layout.
- **No booking name to type.** The name is made from the booking, for example "Tue 6:00 PM singles with Andrea" or "Sat 12/19 8:30 AM doubles with Pat, Sam, Kim", with " (2)" added if another booking already has it. When you edit a booking, a made-up name follows the changes; a name typed by hand in bookings.yaml stays.
- **Updating while the app is open:** setup used to fail with a pip "file in use" error. It now says to close the menu window, waits up to 5 minutes, and carries on by itself once it's closed. It never stops a running booking.
- **Sandbox test:** the test login ("test-no-password") and test bookings now live in a scratch app folder with their own task folder (`\WAC Court Booker\Test\`), so they never appear in the person's menu. A new check confirms the person's own bookings.yaml and tasks are untouched. Older runs' test entries are removed from it.
- **Singles is the default,** and "s" or "d" is enough as an answer.

## 0.1.3

- **Family members at the top of the partner list.** The club site lists family members (Spouse, Child, ...) only on the participants page, which opens once a court is in the cart. The app saves them each time it reaches that page (test booking, real booking). The wizard and menu 7 ("Read a login's family members") can also read them on purpose: they put a quiet 30-minute court in the cart for a few seconds, read the list, then press Back, which empties the cart. Nothing is booked. In the partner list, family members come first and are marked "(family)".
- **Partner picker:** partners are chosen from the buddy list with the arrow keys. Typing narrows the list, Enter chooses and Esc takes back the last pick. The last row, "Someone not on this list", lets you type a family member's full name. When input isn't a console (piped), partners are typed as before.
- **"Run while signed out?":** the question now explains both ways a scheduled task can run, and that the signed-out way stores your Windows user name and password with the task. The wizard and menu 7 use the same wording.
- **Fix: "list index out of range".** When a page script timed out, the error message came back empty, and building it raised IndexError instead of the app's own retryable error. That stopped the test booking on the first slow page, and a real booking would have stopped the same way. Now a slow page is a normal error and gets retried, and the "Booking Details" box is polled through brief page changes.
- **Test booking log:** everything the test booking shows, and any unexpected error with its details, now also goes to the log and to results. An error no longer stops the wizard.

## 0.1.2

- Setup works on a PC without winget, such as Windows Sandbox or some managed or older PCs:
  - **PowerShell 7:** `setup.cmd` downloads PowerShell 7.7.0 into the app's own folder (no admin needed), checked against Microsoft's published SHA-256. The app looks there for PowerShell too.
  - **Python:** setup installs the official Python 3.14.10 for the current user from python.org, checked by SHA-256 and by its Python Software Foundation signature.
- The python.org install shows its progress window and installs only what the app needs (no docs, Tcl/Tk, headers or tests), so it no longer looks hung for 15 minutes.
- `tests/sandbox/run-sandbox-test.ps1`: unattended clean-install test in Windows Sandbox. It never signs in to the club.

## 0.1.1 (ready for a second-PC test)

- Setup installs standard Python 3.13 for the current user when none is found (the Python Install Manager is now the fallback). It also finds a per-user Python that isn't on PATH yet, rebuilds the app's environment if its Python was removed, and clears the "downloaded from the internet" mark on the unzipped files.
- Partner picker: offers to read the buddy list if it hasn't been read yet, and accepts a family member's full name even though they aren't on the buddy list.
- docs/second-pc-test.md: install-and-test checklist for a new PC. README covers downloading from Releases and the SmartScreen prompt.

## 0.1.0 (first release, Windows)

- Menu app and commented `bookings.yaml`: add, edit, remove, skip dates, pause and resume bookings; logins with passwords in Windows Credential Manager; browser choice; signed-out runs; wake timers.
- One Task Scheduler task per booking under `\WAC Court Booker\`: wakes the PC, starts late if it was off, never two copies at once. Weekly tasks start 75 minutes before the window so daylight-saving weeks are still early. Optional "Password" logon for signed-out runs, falling back to "signed in" when the PC refuses.
- Booking engine: stage before W, keep the page fresh until W − 45 s, press from W + 1 s once a second, court and length fallback, no re-press over an unanswered commit (reservation report, then grid), give up at about W + 4 min.
- Singles look in both "2 Singles" and "3.1 Primetime Singles" (evening singles are Primetime); doubles use "1 Doubles".
- Test everything: login, clock, buddy list, read-only dry run, and a real test booking (30 min, more than 24 h away) with confirm and cancel.
- Toasts and a log for every run, plus "missed" toasts when the PC was off at W.
- Test booking checked live: booked on the first press (hidden browser, host plus a household partner), then cancelled. The cancel waits for the site's confirm box before pressing Yes; the Yes button sits hidden in the page beforehand and pressing it early does nothing.
- `setup.cmd` installs PowerShell 7 and Python if missing, the app, its Chromium and a Start-menu shortcut.
