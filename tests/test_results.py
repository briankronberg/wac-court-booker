"""The run ledger (results.py): what's written, and what later runs and the pages read back."""
import json
from datetime import date

from conftest import saved_rows
from wacbooker import paths, results
from wacbooker.engine import RunResult, Slot

DAY = date(2027, 3, 20)


def test_an_attempt_saves_what_later_runs_need():
    res = RunResult("booked", "Booked: Ct 5", slot=Slot("03/20/2027", 420, 90, 5))
    res.attempts = [{"t": 44.9, "outcome": "CONFIRMED"}]
    results.attempt("Sat", DAY, results.MAIN, res, login="me")
    row = saved_rows()[0]
    assert (row["part"], row["day"], row["login"], row["court"], row["attempts"], row["accepted_at"]) == (
        "main", "2027-03-20", "me", 5, 1, 44.9)
    assert results.first_part_court("Sat", DAY, "me", "me") == 5


def test_an_attempt_saves_the_partners_it_booked_with():
    res = RunResult("booked", "Booked: Ct 6", slot=Slot("03/20/2027", 420, 90, 6))
    results.attempt("Sat", DAY, results.MAIN, res, login="dana", partners=["Sam Ortiz"])
    assert saved_rows()[0]["partners"] == ["Sam Ortiz"]


def test_a_guard_slot_round_trips_until_it_is_cancelled():
    res = RunResult("booked", "Booked the guard slot", slot=Slot("03/20/2027", 390, 30, 6))
    results.attempt("Sat", DAY, results.GUARD, res, login="me")
    assert results.guard_slot("Sat", DAY, "me", "me") == Slot("03/20/2027", 390, 30, 6)
    assert results.guard_settled("Sat", DAY, "me", "me") is None
    results.outcome("Sat", DAY, results.GUARD_CANCEL, "cancelled", "Cancelled the guard slot.", login="me")
    assert results.guard_slot("Sat", DAY, "me", "me") is None
    assert results.guard_settled("Sat", DAY, "me", "me") == "cancelled"


def test_already_ran_matches_parts_exactly():
    # The main run cancels the guard slot; that row isn't the guard run having run.
    results.outcome("Sat", DAY, results.GUARD_CANCEL, "cancelled", "Cancelled the guard slot.")
    assert not results.already_ran("Sat", DAY, results.GUARD)
    assert not results.already_ran("Sat", DAY, results.MAIN)
    # A guard run that couldn't start did run.
    results.outcome("Sat", DAY, results.GUARD_NOT_STARTED, "not_booked", "Not booked: locked.")
    assert results.already_ran("Sat", DAY, results.GUARD)


def test_a_booking_note_answers_no_question_about_a_day():
    results.note("Sat", "not_booked", "Not booked: bookings.yaml has a mistake.")
    row = saved_rows()[0]
    assert "day" not in row and "part" not in row
    assert not results.already_ran("Sat", DAY, results.MAIN)
    assert results.shown()[0][0]["message"].startswith("Not booked")


def test_older_lines_without_a_part_or_login_are_the_main_part_of_the_own_login():
    paths.ensure()
    paths.results_file().write_text(json.dumps(
        {"at": "2026-12-05T06:00:40-06:00", "kind": "run", "booking": "Sat", "status": "booked",
         "message": "Booked: Ct 4", "day": DAY.isoformat(), "court": 4}) + "\n", encoding="utf-8")
    assert results.already_ran("Sat", DAY, results.MAIN)
    assert results.first_part_court("Sat", DAY, "me", "me") == 4
    assert results.first_part_court("Sat", DAY, "partner", "me") is None


def test_what_happened_folds_the_guard_cancel_for_the_page_and_the_menu():
    # The guard's cancel is written just before the booking's own row, which carries its text.
    results.outcome("Sat", DAY, results.GUARD_CANCEL, "cancelled", "Cancelled the guard slot (Ct 5).", login="me")
    results.outcome("Sat", DAY, results.MAIN, "booked", "Booked: Ct 5. Cancelled the guard slot (Ct 5).", login="me")
    rows, hidden = results.shown(15)
    assert [r["part"] for r in rows] == ["main"] and hidden == 0


def test_a_first_part_booked_with_book_now_feeds_the_second_session_task():
    res = RunResult("booked", "Booked: Ct 7", slot=Slot("03/20/2027", 420, 60, 7))
    results.attempt("Sat", DAY, results.MAIN, res, login="me", kind="book-now")
    assert results.first_part_court("Sat", DAY, "me", "me") == 7
    assert not results.already_ran("Sat", DAY, results.MAIN)  # the scheduled main run isn't skipped by it
