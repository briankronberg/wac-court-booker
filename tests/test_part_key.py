import json

from wacbooker import scheduler
from wacbooker.config import PartKey


def test_names_on_disk_and_in_task_scheduler_dont_change():
    # results.jsonl, --part and existing scheduled tasks all carry these.
    assert [k.value for k in PartKey] == ["main", "prime", "next", "blocker"]
    assert json.dumps({"part": PartKey.GUARD}) == '{"part": "blocker"}'
    names = [scheduler.task_name("Sat singles", k) for k in PartKey]
    assert [n.removeprefix(scheduler.PREFIX) for n in names] == [
        "Sat singles", "Sat singles (Prime Time part)", "Sat singles (second session)", "Sat singles (blocker)"]
    assert scheduler.task_name("Sat singles", "prime") == names[1]   # a plain string still works


def test_labels_in_logs_and_notifications():
    assert PartKey.MAIN.label == ""
    assert PartKey.GUARD.label == " (guard slot)"
    assert PartKey("next").label == " (second session)"
