# Changelog

## 0.7.14

- **No Prime Time on holiday-hours dates.** On a date with posted holiday hours (such as New Year's Day) the club has no Prime Time, so a singles or ball-machine booking that runs past 9:00 AM or 5:00 PM books in one piece a week ahead, and Book Now works.

## 0.7.13

- **Calendar and time list follow the club's hours.** The court calendar and the booking form's start times match the posted hours, including holiday hours from the club's announcements. A booking that runs past a closing or holiday change is flagged on My bookings.

## 0.7.12

- The README covers installing, the components setup installs, using and uninstalling the app; the design and developer notes are removed.

## 0.7.11

- **What happened names each login's partners.** When logins book together, each row names the login and its partners, for example "Pat with Sam" on one court and "Jo with Kim" on the other. Skipped or missed rows name every login.

## 0.7.10

- **Credential Guard is detected.** On a PC with Windows Credential Guard on, Windows saves signed-out tasks but never starts them. **Run while signed out** is now greyed out, with a note saying why. Bookings run while you're signed in instead (the screen can be locked). The app never asks for your Windows password there.

## 0.7.9

- **Book Now and scheduled runs book the same way.** If the browser won't start, the run says **Not booked** (book on the club site) for every login.
- Notifications for logins booking together name the part, like single-login ones: "(Prime Time part)" or "(second session)". Book Now's notifications do too.
- **Book Now's Prime Time part** says why it stopped if the first part didn't book. When logins book together, it goes ahead if any of them got a first part.
- **Book Now's second session** tries only the court each login got for the first part. If its window isn't open yet, its own task books that court later.
- **Settings save the same way from the menu and the app's page.** If Windows refuses the password for signed-out runs, the menu forgets it and asks again next time. Turning signed-out runs on or off asks for the password again.

## 0.7.8

- **No wrong "PC was off" notice in the spring daylight-saving week.** If that week's early run stopped because a login had no saved password, the weekly task an hour later now sees it and stays quiet.

## 0.7.7

- **Installing a new version updates the scheduled tasks.** Setup re-saves them, so they use the current start times and renew the daylight-saving triggers. Tasks set to run while signed out need your Windows password, so setup leaves those alone and asks you to press Save in the app.

## 0.7.6

- **Booking tasks start 15 minutes before the window, not 75.** For a 7:00 AM Saturday court that's 5:45 AM instead of 4:45 AM. The guard slot and second session move up the same way. Each task has its own one-time trigger for the spring daylight-saving week, worked out two years ahead.

## 0.7.5

- **What happened lists the guard slot's cancel after its booking.** The cancel shows only on the end of the booking's own line. A guard slot the safety check cancels on its own still gets its own line.
- **Fresh page loads at the window run back to back.** The app no longer idles about half a second between reloads while waiting for the club to open a time.
- **The log says which login each line is for** when two logins book together, and leaves out the "not open yet" lines that checked nothing.

## 0.7.4

- **Clear on What happened.** Hides every run so far from the page, so only new runs show. Nothing changes on the club site. The full log and run history are kept, and **Show them** brings cleared runs back.

## 0.7.3

- **My reservations shows who booked each reservation** instead of "FAMILY". **Include family members** is on by default.
- **Cancel works for reservations a family member booked.** If that person's login is in the app, Cancel signs in as them. Otherwise the app says who has to cancel, instead of offering a Cancel the club would refuse.

## 0.7.2

- **Fix: a guard slot could be lost after one failed sign-in.** The guard run and its leftover-slot check now retry a failed sign-in 5 and then 10 seconds later, as bookings do. A wrong password is still not retried.

## 0.7.1

- **Fix: bookings set to run while signed out could silently never run.** Windows saves such tasks but won't start them on some PCs. When you choose signed-out runs, the app first starts a quick test task that way. If Windows won't run it, bookings run while you're signed in instead (the screen can be locked), and the app says why.
- The guard-slot run emails you when it can't book a guard slot, for example when no court is free before your booking.

## 0.7.0

- **Uninstall.** WAC Court Booker appears in Windows **Settings → Apps**. **Uninstall** removes its scheduled tasks, saved passwords, shortcuts and folder (the app, its browser, your bookings and history), and restores the wake-timer setting. It also removes Python and PowerShell 7 if setup installed them. **uninstall.cmd** in the release folder does the same.

## 0.6.5

- **Fix:** shortcuts could show the tennis-ball icon from the wrong copy of the app when setup ran from a source folder. They now always use the installed app's icon.

## 0.6.4

- The desktop and Start-menu shortcuts show the app's tennis ball. Run setup.cmd again (or press **Put one on my desktop** in Settings) to update an existing shortcut.
- Setup no longer shows a long `wacbooker.web` warning while it installs.

## 0.6.3

- **Fix:** when two logins book together and the club site hiccups for one while it gets ready, that login now retries on its own court instead of giving up silently.

## 0.6.2

- **Fix:** dates with a one-digit month or day (like 12/4) weren't recognised in the club's reservation list. The guard court wasn't cancelled after booking, the 2-a-day check could miss reservations, and the check after an unanswered press could miss a booking. All now read these dates correctly.

## 0.6.1

- **Fix:** a booking's second session and guard court never booked, because their scheduled runs stopped at once. Updating is enough; the scheduled tasks stay as they are.

## 0.6.0

- **Book for another login at the same time.** A booking can add another login (for example your partner's) with its own partners. Both book at the same moment, each in its own browser, on different courts, side by side when the club has them.
- **Play again right after.** A booking can add a second session (30, 60 or 90 minutes) that starts when the first ends. It books at its own opening time, on the same court if it's free.
- **Protect the start time.** A booking can book a short guard court just before your time, on the court you want, so nobody can book a longer time that runs into yours. The app cancels it once your own booking is settled.
- **Email after each booking (optional).** In **Settings**, set an address and your mail account's app password (kept in Windows Credential Manager). Each run sends one short email saying how it went. **Send test email** checks it.
- **Faster at the opening moment.** The app sets its timing by the club site's clock just before the booking opens, reloads the booking page repeatedly, and presses the moment the club opens it.
- **Late starts still book.** If the PC wakes late, the app books whatever is open, up to 20 minutes after the booking opened.
- **Fix:** two bookings running at the same time in Edge or Chrome no longer get in each other's way.

## 0.5.1

- **Reset** on the booking form, next to **Cancel**: clears every field. When changing a saved booking, it restores the saved values.

## 0.5.0

- **Book Now.** A new button next to **Save booking** books straight away when the club is already taking bookings for that time (a week ahead, or a day ahead in Prime Time). It is greyed out until everything is chosen and the time is open; the note above the buttons says when it opens. It asks you to confirm first. For a weekly booking it books the soonest such day if that's open; **Save booking** still books every week after.
- One-off dates can be any day from today. **Save booking** is greyed out for a date the club has already opened.
- **See Available Courts** works for weekly bookings too (it opens on the booking's next date).

## 0.4.3

- **Name the people booking courts.** In **See Available Courts**, press a booked court and type who it is. The calendar then shows that person's first initial and full last name on all their bookings. Names are kept on this PC only and must fit the club's short form (for "Gar, P.", a first name starting with P and a last name starting with Gar). Leave the name empty to forget it.

## 0.4.2

- **See Available Courts shows who booked each court.** A booked half hour shows the booker as a first initial and last name. The club gives only the first few letters of the last name, so your buddies and family show in full and anyone else shows as the club gives it, such as "P. Gar…". Point at a cell for its full text.

## 0.4.1

- **A day you've already filled is caught.** The club allows 2 reservations per login per day and won't take one that overlaps your own, and it turns such a booking away without saying why. A booking now checks your reservations for that day first and stops with the reason if the day is full or the time clashes. **Validate booking** warns about it too, and the menu's test booking skips such days.
- **Fix: after a cancel,** the app showed the club's question ("Do you want to cancel the service?") as its answer. It now says the reservation was cancelled.

## 0.4.0

- **Ball machines.** A booking can be a ball machine instead of singles or doubles: the **Genie** (works with its phone app), the **regular** one, or **either** (Genie first). The app books the machine and a court that takes it (2, 3, 8, 9 or 10) together, when the booking opens. Prime Time ball machines book 24 hours ahead, like singles. **See Available Courts** shows each machine's free times, and **Validate booking** checks the machine too.
- **My reservations.** Lists what's booked on the club site for the next 30 days (or dates you pick), optionally with your family members' reservations, and cancels one after asking. It warns when a cancel is inside 24 hours and the club charges a fee. Cancels show in **What happened** and as a notification.
- Ball machine bookings go straight through the club's booking request.

## 0.3.2

- **Fix: the calendar showed the wrong day** when reopened for another date. It now follows the date you pick and has its own date box.
- **Fix: courts 8, 9 and 10 in the calendar.** Availability now covers all 8 courts.
- **Much faster.** The calendar and the court check read a whole day in one request: a few seconds the first time (signing in), about a second after that.
- The calendar says why a court is taken (**Booked**, or **Blocked** for a lesson, league, event or closing), shows when each ball machine is free, and greys out times already past. Press an open court to use that date, time and court in your booking.
- **Calendar view** is now **See Available Courts**, and opens on today if no date is picked.
- **Are courts open?** is now **Validate booking**, next to **Save booking**. It also works for weekly bookings.

## 0.3.1

- **Fix: courts 8, 9 and 10 were never seen.** The club's court sheet opens with only courts 2-6 selected. The app now selects every court before reading it, which also shows the 5:00 and 5:30 AM times on those courts.
- Calendar view: taken half hours now say "Taken" in a solid block.
- **A first install always puts the WAC Court Booker shortcut on the desktop.** Setup no longer asks. Updates refresh the shortcut if it's there and don't bring it back if you deleted it; **Settings → Desktop shortcut** makes it again. `setup.cmd -DesktopShortcut No` installs without one.

## 0.3.0

- **Court availability for one-off bookings.** Next to **Just once**:
  - **Are courts open?** says which courts are free at your date and time, and whether your first-choice court is one of them. It also checks shorter lengths if you allow them.
  - **Calendar view** opens a window with all 8 courts for the day, half hour by half hour: open, taken, Prime Time marked, your time outlined. It has Refresh, Day before and Day after.
  - Both only read the court sheet; nothing goes in your cart.
- **Fix: family members weren't found** when one of them already had 2 reservations that day. The app now reads every row.

## 0.2.0

- **A window instead of the text menu.** The Start-menu and desktop shortcuts open the app in its own window, with three pages: My bookings, What happened and Settings. Booking a court is one form of large buttons, and it reads the booking back in plain words before you save. Each booking has Change, Skip a week, Pause and Remove.
- **First run:** after setup, the window walks through signing in to the club, getting the PC ready (wake timers, clock, signed-out runs), finding family members and booking the first court.
- **Updates:** the window checks GitHub for a newer release each time it opens, and on **Check for updates**. When there is one, it shows the download link and the steps.
- Club-site checks show their progress in the window. The test booking's questions are Yes/No buttons.
- The window is served only to this PC and locked with a random key. It stops a few minutes after you close it, and setup closes it before updating.
- `wac-booker menu` still opens the text menu.
- **Settings → Desktop shortcut** puts a shortcut to the window on the desktop, or makes it again.
- **Prime Time** (Monday-Friday 9:00-10:30 AM, Monday-Thursday 5:00-8:00 PM), where the club opens singles courts only 24 hours ahead:
  - Singles entirely in Prime Time are booked 24 hours ahead instead of a week ahead. Doubles are unchanged.
  - Singles that run into or out of Prime Time are booked in two parts: the regular hours a week ahead, then the Prime Time part 24 hours ahead on the same court if it's free (only if the first part was booked). Each part counts toward the 2 reservations a day.
  - The booking form warns when a singles time touches Prime Time and offers nearby times that stay on one side. Each booking card says how Prime Time affects it.
- My bookings explains the booking limits and lists the Prime Time hours.
- About shows links to the app's GitHub page and the WAC Tennis FAQ.

## 0.1.8

- **Desktop shortcut:** setup asks once whether to put a WAC Court Booker shortcut on the desktop as well as in the Start menu. The answer is remembered, so updates don't ask again. `setup.cmd -DesktopShortcut Yes|No` answers without asking.

## 0.1.7

- Internal changes only.

## 0.1.6

- Menu 1 says how often a booking runs: "Next runs, every week until you remove or pause it" for a weekly booking, or "Runs once" for a one-off. The two runs listed are only the next ones.

## 0.1.5

- **Clearer layout for menu 1 (Show my bookings):** each booking says what it books ("Every Tuesday, 6:00 to 6:30 AM, singles with ..."), its courts in order and its login. Under "Next runs (courts open 1 week + 1 hour ahead)", each line pairs the moment the app books with the court time it books, and when the PC must be on. That time shows its date when it falls on the day before. The task line says "Scheduled task".

## 0.1.4

- **Fix: reading family members found nobody.** The reader took each row's empty checkbox cell as the name. It now reads the cells that have text. If it still finds nothing, it logs the table's layout.
- **No booking name to type.** The name is made from the booking, for example "Tue 6:00 PM singles with Pat" or "Sat 12/19 8:30 AM doubles with Pat, Sam, Jo", with " (2)" added if another booking already has it. When you edit a booking, a made-up name follows the changes; a name typed in bookings.yaml stays.
- **Updating while the app is open:** setup now says to close the menu window, waits up to 5 minutes, and carries on by itself once it's closed. It never stops a running booking.
- **Singles is the default,** and "s" or "d" is enough as an answer.

## 0.1.3

- **Family members at the top of the partner list.** The app saves family members when it reaches the participants page (test or real booking). The wizard and menu 7 ("Read a login's family members") can also read them: a quiet 30-minute court goes in the cart for a few seconds, then Back empties the cart. Nothing is booked. Family members come first and are marked "(family)".
- **Partner picker:** choose partners from the buddy list with the arrow keys. Typing narrows the list, Enter chooses, and Esc takes back the last pick. "Someone not on this list" lets you type a family member's full name. Piped input types partners as before.
- **"Run while signed out?":** explains both ways a scheduled task can run, and that the signed-out way stores your Windows user name and password with the task.
- **Fix: "list index out of range"** stopped the test booking on a slow page. A slow page is now a normal error and is retried.
- **Test booking log:** everything the test booking shows, and any unexpected error, now also goes to the log. An error no longer stops the wizard.

## 0.1.2

- **Setup works on a PC without winget,** such as Windows Sandbox or some managed or older PCs:
  - **PowerShell 7:** `setup.cmd` downloads PowerShell 7.7.0 into the app's own folder (no admin needed), checked against Microsoft's published SHA-256. The app looks there for PowerShell too.
  - **Python:** setup installs Python 3.14.10 for the current user from python.org, checked by SHA-256 and by its Python Software Foundation signature.
- The python.org install shows its progress window and installs only what the app needs.

## 0.1.1

- Setup installs standard Python 3.13 for the current user when none is found (the Python Install Manager is the fallback). It also finds a per-user Python that isn't on PATH yet, rebuilds the app's environment if its Python was removed, and clears the "downloaded from the internet" mark on the unzipped files.
- Partner picker: offers to read the buddy list if it hasn't been read yet, and accepts a family member's full name even though they aren't on the buddy list.

## 0.1.0

- Menu app and commented `bookings.yaml`: add, edit, remove, skip dates, pause and resume bookings; logins with passwords in Windows Credential Manager; browser choice; signed-out runs; wake timers.
- One Task Scheduler task per booking under `\WAC Court Booker\`: wakes the PC, starts late if it was off, never two copies at once. Weekly tasks start 75 minutes before the window. Optional "Password" logon for signed-out runs, falling back to "signed in" when the PC refuses.
- Booking engine: stages the booking before the window, keeps the page fresh until 45 seconds before it, then presses once a second from 1 second after the window opens, with court and length fallback. It doesn't re-press over an unanswered commit, and gives up about 4 minutes after the window.
- Singles look in both "2 Singles" and "3.1 Primetime Singles"; doubles use "1 Doubles".
- Test everything: login, clock, buddy list, read-only dry run, and a real test booking (30 minutes, more than 24 hours away) with confirm and cancel.
- Toasts and a log for every run, plus "missed" toasts when the PC was off at the window.
- `setup.cmd` installs PowerShell 7 and Python if missing, the app, its Chromium and a Start-menu shortcut.
