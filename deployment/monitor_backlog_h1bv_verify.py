"""Read-only h1bv preservation/runtime/route verification against held backup."""
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile

root = Path(sys.argv[1])
label = sys.argv[2]
before = json.loads((root / "before-spool.json").read_text())
after = json.loads((root / (label + "-spool.json")).read_text())
old_events = {r[0]: r[1:] for r in before["events"]}
new_events = {r[0]: r[1:] for r in after["events"]}
assert old_events.keys() <= new_events.keys()
assert all(new_events[key][0] == value[0] and new_events[key][4] == value[4]
           and new_events[key][1] >= value[1] and new_events[key][2] >= value[2]
           for key, value in old_events.items())
old = {(r["kind"], r["id"]): r for r in before["projections"]}
new = {(r["kind"], r["id"]): r for r in after["projections"]}
assert old.keys() <= new.keys()
receipts = {k: v for k, v in old.items() if k[0] == "alerts" and json.loads(v["payload"])["state"] in ("sent", "uncertain")}
assert all(new[k]["payload"] == v["payload"] for k, v in receipts.items())
db = sqlite3.connect("file:/srv/data/epinews/monitoring/spool/monitor.sqlite3?mode=ro", uri=True)
db.execute("BEGIN")
cold = root / "verification-cold.sqlite3"
if not cold.exists():
    with tarfile.open(root / "monitoring.tar") as archive:
        cold.write_bytes(archive.extractfile("monitoring/spool/monitor.sqlite3").read())
prior = sqlite3.connect(str(cold))
details = dict(db.execute("SELECT event_id,envelope FROM events"))
evicted = []
for key, envelope, acknowledged, processed in prior.execute("SELECT event_id,envelope,acknowledged,processed FROM events"):
    if envelope and not details[key]:
        assert acknowledged == processed == 1, "Unacknowledged detail eviction"
        evicted.append(key)
    elif envelope:
        assert envelope == details[key], "Prior envelope changed"
memberships = {}
for table in ("incident_events", "attempts", "successful_attempts", "conflicts"):
    a = set(prior.execute(f"SELECT * FROM {table}"))
    b = set(db.execute(f"SELECT * FROM {table}"))
    if table == "incident_events":
        assert {(r[0], r[1]) for r in a} <= {(r[0], r[1]) for r in b}
    else:
        assert a <= b
    memberships[table] = len(a)
db.close()
prior.close()
containers = {r["Name"]: r for r in json.loads((root / "before-containers.json").read_text())}
current = {r["Name"]: r for r in json.loads((root / (label + "-containers.json")).read_text())}
preserved = []
unrelated = []
for name, item in containers.items():
    if item["Config"].get("Labels", {}).get("com.docker.compose.project") != "epinews":
        assert current[name]["Id"] == item["Id"] and current[name]["State"]["StartedAt"] == item["State"]["StartedAt"], name
        assert current[name]["State"]["Status"] == item["State"]["Status"], name
        unrelated.append(name)
    if name == "/epinews-monitor-1" or not item["State"]["Running"]:
        continue
    assert current[name]["Id"] == item["Id"] and current[name]["State"]["StartedAt"] == item["State"]["StartedAt"], name
    preserved.append(name)
assert dict(v.split("=", 1) for v in containers["/epinews-monitor-1"]["Config"]["Env"]) == dict(
    v.split("=", 1) for v in current["/epinews-monitor-1"]["Config"]["Env"])
for field in ("Cmd", "Entrypoint", "User", "WorkingDir"):
    assert containers["/epinews-monitor-1"]["Config"][field] == current["/epinews-monitor-1"]["Config"][field], field
assert sorted(containers["/epinews-monitor-1"]["Mounts"], key=lambda v: v["Destination"]) == sorted(
    current["/epinews-monitor-1"]["Mounts"], key=lambda v: v["Destination"])
gateway = "789541"
gateway_lines = [[line for line in (root / name).read_text().splitlines() if line.split()[:1] == [gateway]]
                 for name in ("before-gateway.txt", label + "-gateway.txt")]
assert gateway_lines[0] and gateway_lines[0] == gateway_lines[1], "Shared gateway changed"
services = {name: {"status": item["State"]["Status"], "health": item["State"].get("Health", {}).get("Status"),
                   "restarts": item["RestartCount"], "image": item["Image"]}
            for name, item in current.items() if item["Config"].get("Labels", {}).get("com.docker.compose.project") == "epinews"}
assert len(services) == 9
assert all(item["status"] == "running" and item["health"] in (None, "healthy") and item["restarts"] == 0
           for item in services.values()), services
code = 'import pathlib,hashlib,json;print(json.dumps({str(p.relative_to("/app/newsletter")):hashlib.sha256(p.read_bytes()).hexdigest() for p in pathlib.Path("/app/newsletter").glob("*.py")},sort_keys=True))'
modules = {}
for image, name in (("epinews-monitor:before-h1bv", "before"), ("epinews-monitor:h1bv-r2", "after")):
    modules[name] = json.loads(subprocess.check_output(["docker", "run", "--rm", "--network", "none", "--entrypoint", "python", image, "-c", code], text=True))
    (root / ("modules-" + name + ".json")).write_text(json.dumps(modules[name], sort_keys=True))
assert [key for key in modules["before"] if modules["before"][key] != modules["after"][key]] == ["monitor.py"]
assert hashlib.sha256(Path("/srv/apps/source/SehaRadar/backend/newsletter/monitor.py").read_bytes()).hexdigest() == modules["after"]["monitor.py"]
routes = []
for host, path, expected in (("seharadar.com", "/", 301), ("seharadar.com", "/health", 200),
        ("seharadar.com", "/news/", 200), ("seharadar.com", "/weekly-newsletter/", 200),
        ("seharadar.com", "/tag/weekly-newsletter/", 200), ("seharadar.com", "/ghost/", 200),
        ("seharadar.com", "/monitoring/", 302), ("seharadar.com", "/monitoring/api/incidents", 302),
        ("origin.seharadar.com", "/health", 200), ("origin.seharadar.com", "/news/", 200),
        ("origin.seharadar.com", "/monitoring/", 302), ("origin.seharadar.com", "/monitoring/api/incidents", 302)):
    url = "https://" + host + path
    status = int(subprocess.check_output(["curl", "-sS", "--max-time", "20", "-o", "/dev/null", "-w", "%{http_code}", url], text=True))
    routes.append({"url": url, "status": status, "expected": expected})
    assert status == expected, routes[-1]
result = {"event_identities_preserved": len(old_events), "receipts_byte_identical": len(receipts),
          "prior_incidents_preserved": sum(k[0] == "incidents" for k in old),
          "only_acknowledged_processed_details_evicted": len(evicted), "evicted_event_ids": evicted,
          "membership_history_preserved": memberships, "running_container_markers_preserved": preserved,
          "routes": routes, "runtime_module_changes": ["monitor.py"], "monitor_config_preserved": True}
result.update(shared_gateway_pid=int(gateway), services=services,
              unrelated_container_markers_preserved=len(unrelated),
              unrelated_running_markers_preserved=sum(containers[name]["State"]["Running"] for name in unrelated))
(root / (label + "-verification.json")).write_text(json.dumps(result, sort_keys=True))
print(json.dumps({k: v for k, v in result.items() if k != "evicted_event_ids"}, sort_keys=True))
