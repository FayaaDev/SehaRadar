"""Scoped h1bv production evidence; run as root on Fayaalink."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone


def run(*args):
    return subprocess.check_output(args, text=True)


def snapshot(root, label):
    ids = run("docker", "ps", "-aq").split()
    (root / (label + "-containers.json")).write_text(run("docker", "inspect", *ids))
    (root / (label + "-gateway.txt")).write_text(run("ps", "-eo", "pid,lstart,args"))
    db = sqlite3.connect("file:/srv/data/epinews/monitoring/spool/monitor.sqlite3?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("BEGIN")
    data = {"observed_at": datetime.now(timezone.utc).isoformat()}
    data["cursors"] = {r[0]: json.loads(r[1]) for r in db.execute("SELECT * FROM cursors")}
    data["projections"] = [dict(r) for r in db.execute("SELECT * FROM projections ORDER BY kind,id")]
    data["event_totals"] = [list(r) for r in db.execute("SELECT acknowledged,processed,blocked,envelope='',count(*),sum(length(envelope)) FROM events GROUP BY 1,2,3,4")]
    data["pages"] = {key: db.execute("PRAGMA " + key).fetchone()[0] for key in ("page_count", "freelist_count", "page_size")}
    data["events"] = [list(r) for r in db.execute("SELECT event_id,digest,acknowledged,processed,incident_id,blocked FROM events ORDER BY event_id")]
    data["fingerprints"] = {}
    for table in ("incident_events", "attempts", "successful_attempts", "conflicts", "groups"):
        rows = [list(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY 1,2")]
        data["fingerprints"][table] = {"rows": len(rows), "sha256": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()}
    db.close()
    (root / (label + "-spool.json")).write_text(json.dumps(data, sort_keys=True))
    cursor = data["cursors"].get("canonical", {})
    code = '''import json,sys
from newsletter import monitor as m
import psycopg,os
cursor=json.loads(sys.stdin.read())
with psycopg.connect(os.environ["DATABASE_URL"]) as c:
 c.execute("SET TRANSACTION READ ONLY")
 operational=cursor.get("operational",["0001-01-01T00:00:00Z", ""])
 canonical=cursor.get("canonical",{})
 result={"observed_at":m._stamp(),"cursor":cursor}
 result["operational"]=list(c.execute("SELECT count(*),min(ingested_at),max(ingested_at) FROM newsletter_monitoring_events WHERE (ingested_at,event_id)>(%s,%s)",operational).fetchone())
 result["operational_high"]=c.execute("SELECT ingested_at,event_id FROM newsletter_monitoring_events ORDER BY ingested_at DESC,event_id DESC LIMIT 1").fetchone()
 result["newsletter_events"]=list(c.execute("SELECT count(*),min(id),max(id) FROM newsletter_events WHERE id>%s",(canonical.get("newsletter_events",0),)).fetchone())
 position=canonical.get("newsletter_source_assessment_attempts",["0001-01-01T00:00:00Z",0,0])
 result["assessments"]=list(c.execute("SELECT count(*),min(completed_at),max(completed_at) FROM newsletter_source_assessment_attempts WHERE (completed_at,assessment_id,attempt)>(%s,%s,%s)",position).fetchone())
 result["lag_seconds"]=max(0,(m._dt(result["observed_at"])-m._dt(operational[0])).total_seconds())
 print(json.dumps(result,default=str,sort_keys=True))
'''
    result = subprocess.run(["docker", "exec", "-i", "epinews-backend-1", "python", "-c", code], input=json.dumps(cursor), text=True, check=True, capture_output=True)
    (root / (label + "-canonical.json")).write_text(result.stdout)
    print(result.stdout)


root = Path(sys.argv[2])
if sys.argv[1] == "backup":
    root.mkdir(mode=0o700)
    os.chmod(root, 0o700)
    subprocess.run(["setfacl", "-b", str(root)], check=True)
    source = Path("/srv/apps/source/SehaRadar")
    deployed = Path("/srv/docker/epinews")
    for src, dst in ((source / "backend/newsletter/monitor.py", "monitor-before.py"),
                     (source / "tests/newsletter/test_monitor.py", "test_monitor-before.py")):
        shutil.copy2(src, root / dst)
    for name in ("docker-compose.yml", "fayaalink.compose.yml", ".env", "monitoring.env", "monitoring-identity.env"):
        shutil.copy2(deployed / name, root / name)
    (root / "monitor-image.json").write_text(run("docker", "image", "inspect", "epinews-monitor:z20t"))
    subprocess.run(["docker", "tag", "epinews-monitor:z20t", "epinews-monitor:before-h1bv"], check=True)
    subprocess.run(["docker", "stop", "epinews-monitor-1"], check=True)
    try:
        snapshot(root, "before")
        subprocess.run(["tar", "-cf", str(root / "monitoring.tar"), "-C", "/srv/data/epinews", "monitoring"], check=True)
        (root / "monitoring.tar.sha256").write_text(hashlib.sha256((root / "monitoring.tar").read_bytes()).hexdigest() + "\n")
        subprocess.run(["tar", "-tf", str(root / "monitoring.tar")], check=True, stdout=subprocess.DEVNULL)
    finally:
        subprocess.run(["docker", "start", "epinews-monitor-1"], check=True)
    (root / "ROLLBACK.txt").write_text("Hold monitor only. Restore monitor-before.py to canonical backend/newsletter/monitor.py; restore services.monitor.image to epinews-monitor:before-h1bv in deployed overlay. Recreate monitor only using explicit deployed root/overlay/.env and processing/monitoring profiles. Keep current spool, cursors, receipts and all resumed evidence; never overwrite with the cold backup. Backend/worker unchanged.\n")
elif sys.argv[1] == "snapshot":
    snapshot(root, sys.argv[3])
else:
    raise SystemExit("backup|snapshot")
