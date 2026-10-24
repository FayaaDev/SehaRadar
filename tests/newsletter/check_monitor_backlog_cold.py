"""Offline h1bv regression against an operator-supplied cold spool and batch."""
import json
from pathlib import Path
import tarfile
from unittest.mock import patch

from newsletter import monitor as m
from test_monitor import PG


with tarfile.open("/evidence/monitoring.tar") as archive:
    Path("/tmp/monitor.sqlite3").write_bytes(archive.extractfile("monitoring/spool/monitor.sqlite3").read())
db = m.open_spool("/tmp/monitor.sqlite3")
batch = json.loads(Path("/evidence/canonical-batch.json").read_text())
before_events = {r[0]: tuple(r[1:]) for r in db.execute(
    "SELECT event_id,digest,acknowledged,processed,incident_id,blocked FROM events")}
before_receipts = dict(db.execute("SELECT id,payload FROM projections WHERE kind='alerts'"))
before_incidents = set(r[0] for r in db.execute("SELECT id FROM projections WHERE kind='incidents'"))
before_pending = dict(db.execute("SELECT event_id,envelope FROM events WHERE acknowledged=0"))
before_cursor = m._cursor(db, "canonical")
cycles = []
for _ in range(30):
    result = m.collect_once(db, now=m._stamp(), probes={}, canonical_reader=lambda **_: batch)
    cycles.append(result)
    if m._cursor(db, "canonical") == batch["next_cursor"]:
        break
    # Production schedules the existing bounded maintenance independently too.
    m.cleanup_once(db, now=m._stamp(), connect=None)
after_events = {r[0]: tuple(r[1:]) for r in db.execute(
    "SELECT event_id,digest,acknowledged,processed,incident_id,blocked FROM events")}
assert all(after_events[key][0:2] == value[0:2] and after_events[key][4] == value[4]
           and (not value[2] or after_events[key] == value)
           for key, value in before_events.items()), "Existing identities/barriers changed"
assert all(dict(db.execute("SELECT id,payload FROM projections WHERE kind='alerts'")).get(key) == value
           for key, value in before_receipts.items()), "Existing receipt changed"
assert before_incidents <= set(r[0] for r in db.execute("SELECT id FROM projections WHERE kind='incidents'"))
assert all(dict(db.execute("SELECT event_id,envelope FROM events WHERE acknowledged=0")).get(key) == value
           for key, value in before_pending.items()), "Unacknowledged detail lost"
result = {"cycles": cycles, "prior_events_preserved": len(before_events),
          "prior_receipts_preserved": len(before_receipts), "prior_incidents_preserved": len(before_incidents),
          "cursor_advanced": m._cursor(db, "canonical") == batch["next_cursor"],
          "pages": db.execute("PRAGMA page_count").fetchone()[0],
          "free_pages": db.execute("PRAGMA freelist_count").fetchone()[0]}
print(json.dumps(result, sort_keys=True))
assert result["cursor_advanced"], "Captured canonical batch remains stuck"
assert before_cursor != batch["next_cursor"]
assert all(db.execute("SELECT 1 FROM events WHERE event_id=?", (item["event_id"],)).fetchone()
           for item in batch["events"]), "Batch evidence missing"

pg = PG()
steady = []
for index in range(30):
    items = [m._event(db, "monitor", "read_probe", "offline_check", "expected", m._stamp()) for _ in range(50)]
    next_batch = {"events": items, "next_cursor": {"offline_batch": index}, "coverage": {}}
    for retry in range(40):
        completed_sweep = m._cursor(db, "event_repack_through") == 0
        collected = m.collect_once(db, now=m._stamp(), probes={}, canonical_reader=lambda **_: next_batch)
        with patch.object(m, "ingest_events", pg.ingest):
            replayed = m.replay_once(db, now=m._stamp(), connect=lambda: pg)
        assert not replayed["errors"], replayed
        if completed_sweep:
            assert not collected["errors"], "Completed sweep still stalls canonical admission"
        if m._cursor(db, "canonical") == next_batch["next_cursor"]:
            break
    else:
        raise AssertionError("Sustained canonical batch stuck")
    steady.append({"batch": index, "retries": retry, "sweep_completed": m._cursor(db, "event_repack_through") == 0})
assert all(row["sweep_completed"] and row["retries"] == 0 for row in steady[-10:]), steady
assert m._get(db, "state", "gap:spool_pressure") is None, "Unacknowledged detail pressure"
print(json.dumps({"sustained_batches": steady, "synthetic_replay_events": len(pg.events)}, sort_keys=True))
