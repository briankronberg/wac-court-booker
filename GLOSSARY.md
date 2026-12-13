# WAC Court Booker

Books tennis courts at WAC Hartland the moment each booking window opens, for one or several club logins.

## Language

**Booking**:
A standing or one-off request for a court at a set day, time and length, with a court preference list.
_Avoid_: reservation (that's what the club holds once a **Booking** succeeds), job

**Window**:
The moment a slot becomes bookable on the club site: 169 hours before it starts.
_Avoid_: release time, opening

**Part**:
One separately booked piece of a **Booking** on a given day: the main part, the Prime Time part, the second session, or the **Guard slot**.
_Avoid_: segment, leg

**Guard slot**:
A short **Part** booked an hour before the main part, one **Window** earlier, so the court stays held until the main part is booked, then cancelled.
_Avoid_: blocker (kept only in existing task names and saved records)

**Outcome**:
What one **Part** of a **Booking** came to on one day for one login: booked, not booked, skipped, missed, kept or cancelled.
_Avoid_: result (too general), status

**Booking note**:
A record about a **Booking** that isn't tied to a day or **Part**, such as a run that stopped because bookings.yaml couldn't be read.
_Avoid_: error record
