"""One-time bounded drain using the deployed monitor engine; monitor must be held."""
import json
import os
import time

import psycopg

from newsletter import monitor as m

spool = m.open_spool(os.environ.get("MONITORING_SPOOL_PATH", "/var/lib/epinews-monitor/monitor.sqlite3"))


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3,
                          options="-c statement_timeout=2000 -c lock_timeout=1000")


def reader(*, cursor, limit):
    with connect() as conn, conn.transaction():
        return m.read_inputs(conn, cursor=cursor, limit=limit)


start = time.monotonic()
pressure = m._get(spool, "state", "gap:spool_pressure", {}).get("dropped_events", 0)
for cycle in range(2000):
    if time.monotonic() - start > 600:
        raise RuntimeError("Bounded recovery deadline reached")
    collected = m.collect_once(spool, now=m._stamp(), probes={}, canonical_reader=reader)
    replayed = m.replay_once(spool, now=m._stamp(), connect=connect)
    assert not replayed["errors"], replayed
    assert m._get(spool, "state", "gap:spool_pressure", {}).get("dropped_events", 0) == pressure, "Unacknowledged detail pressure"
    cursor = m._cursor(spool, "canonical")
    with connect() as conn:
        operational = conn.execute("SELECT count(*) FROM newsletter_monitoring_events WHERE (ingested_at,event_id)>(%s,%s)",
                                   cursor["operational"]).fetchone()[0]
        events = conn.execute("SELECT count(*) FROM newsletter_events WHERE id>%s",
                              (cursor["canonical"]["newsletter_events"],)).fetchone()[0]
        assessments = conn.execute("SELECT count(*) FROM newsletter_source_assessment_attempts "
            "WHERE (completed_at,assessment_id,attempt)>(%s,%s,%s)",
            cursor["canonical"]["newsletter_source_assessment_attempts"]).fetchone()[0]
    if cycle % 10 == 0 or operational < 100:
        print(json.dumps({"cycle": cycle, "elapsed_seconds": time.monotonic() - start,
                          "operational_remaining": operational, "canonical_events_remaining": events,
                          "assessments_remaining": assessments, "collected": collected, "replayed": replayed}), flush=True)
    if operational == events == assessments == 0 and not collected["errors"] and replayed["remaining"] == 0:
        break
else:
    raise RuntimeError("Bounded recovery cycle limit reached")
spool.close()
