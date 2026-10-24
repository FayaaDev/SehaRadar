"""Standalone monitoring smoke: self-check | preflight | seed | verify | loop | faults | liveness | persistence.

Always use compose.monitoring.yml and an explicit MONITORING_SMOKE_VOLUME_PREFIX.
No live providers. Host faults/liveness/persistence change service state and require
coordinator authorization. verify runs observation writes; it is not read-only.
Run in the backend with PYTHONPATH=/app:/workspace/tests/newsletter; host actions
use only stdlib and Docker. Fixture state is retained, never silently re-seeded.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
STATE = Path("/home/epinews/monitoring-acceptance.json")
FILE_VOLUMES = ("spool", "ghost_content", "smoke_state", "auth_keys", "changedetection",
                "backend_logs", "worker_logs", "renderer_logs", "synthetic_logs")


def volume_prefix():
    value = os.environ.get("MONITORING_SMOKE_VOLUME_PREFIX", "")
    if not re.fullmatch(r"epinews-smoke-monitoring-[a-zA-Z0-9][a-zA-Z0-9_.-]*", value):
        raise ValueError("Set an explicit epinews-smoke-monitoring-* volume prefix")
    return value


def report(gate, **result):
    print(json.dumps({"gate": gate, **result}, default=str), flush=True)


def sql(statement, args=()):
    from newsletter.db import connect
    with connect() as conn:
        cursor = conn.execute(statement, args)
        return cursor.fetchall() if cursor.description else []


def environment():
    os.umask(0o077)
    assert os.environ["MONITORING_ENVIRONMENT"] == "epinews-smoke"
    assert os.environ["DATABASE_URL"].endswith("@database:5432/epinews")
    key = json.loads(Path("/home/epinews/ghost-smoke.json").read_text())["key"]
    os.environ.update(GHOST_ADMIN_API_KEY=key, GHOST_PUBLISHING_ENABLED="true", IMAGE_API_KEY="")


def api(path, *, method="GET", payload=None, telegram=False):
    import httpx
    from monitoring_fixture import token
    headers = {"Authorization": "Bearer smoke-telegram-token"} if telegram else {"Cf-Access-Jwt-Assertion": token()}
    with httpx.Client(timeout=45, trust_env=False) as client:
        response = client.request(method, "http://ui:8080" + path, headers=headers, json=payload)
    assert response.status_code == 200, (path, response.status_code)
    assert "no-store" in response.headers["cache-control"]
    return response.json()


def seed():
    import httpx
    import httpx2
    import ghost_smoke
    from fixture import PNG
    from newsletter import worker, publication, source_assessment as assessment, digest, buffer_x
    from newsletter.services import sync_sources, ServiceError
    from test_source_assessment import payload
    assert not STATE.exists(), "Retain previous evidence; seed is intentionally single-use"
    assert all(r["source_url"] in ("https://example.test/monitoring-supplied", "https://example.test/automatic") for r in
               sql("SELECT source_url FROM newsletter_jobs")), "No unrelated queue may be processed"
    # A failed seed can already have external writes without its final JSON.
    with STATE.with_suffix(".started").open("x") as marker:
        marker.write(datetime.now(timezone.utc).isoformat())
    if not ghost_smoke.STATE.exists():
        ghost_smoke.setup()
    environment()
    from newsletter.db import initialize
    initialize()
    with httpx.Client(timeout=30, trust_env=False) as client:
        existing = sql("SELECT id FROM newsletter_sources WHERE title='SYNTHETIC monitoring source' ORDER BY id LIMIT 1")
        watch = str(existing[0]["id"]) if existing else client.post("http://changedetection:5000/api/v1/watch", headers={"x-api-key": "smoke-cd-key"},
            json={"url": "http://11.203.0.2:8090/source", "title": "SYNTHETIC monitoring source",
                  "fetch_backend": "html_requests", "paused": True}).json()["uuid"]
        try:
            sync_sources()
        except ServiceError:
            assert sql("SELECT error FROM newsletter_sources WHERE id=%s", (watch,))[0]["error"]
    assert sql("SELECT enabled FROM newsletter_sources WHERE id=%s", (watch,))[0]["enabled"] is False
    supplied = {"bot_id": 123, "telegram_user_id": 456, "telegram_chat_id": -123456,
        "message_id": 9001, "url": "https://example.test/monitoring-supplied",
        "source_title": "SYNTHETIC supplied source — مصدر اصطناعي",
        "source_text": "# SYNTHETIC source\n\nThis is synthetic saved source evidence, not news.\n"
                       "Image caption: Synthetic caption\nImage credit: Synthetic owner\n"}
    item = api("/api/telegram/fast-track", method="POST", payload=supplied, telegram=True)
    receipt = api("/api/telegram/fast-track/image", method="POST", telegram=True,
        payload={k: supplied[k] for k in ("bot_id", "telegram_user_id", "telegram_chat_id")} |
        {"message_id": 9002, "source_message_id": 9001, "image_base64": base64.b64encode(PNG).decode(), "image_mime": "image/png"})
    assert receipt["status"] == "accepted"
    assert api("/api/telegram/fast-track", method="POST", payload=supplied, telegram=True)["job_id"] == item["job_id"]
    sql("UPDATE newsletter_jobs SET available_at=now() WHERE id=%s AND status='failed' AND attempts=1", (item["job_id"],))
    worker.process_one(item["job_id"], fast_track_only=True)
    story = sql("SELECT id FROM newsletter_stories WHERE job_id=%s", (item["job_id"],))[0]["id"]
    publication.process_publication(story)
    publication.process_published_image(story)
    # Current automatic source policy: saved fresh capture, actual SDK MockTransport,
    # bounded assessment and generation calls; the general worker stays held.
    source = uuid4()
    from newsletter.db import connect
    with connect() as conn:
        assessment.activate(conn)
    sql("""INSERT INTO newsletter_sources(id,title,url,article_mode)
        VALUES (%s,'SYNTHETIC automatic source','https://example.test/automatic',true) RETURNING id""", (source,))
    saved = sql("""SELECT j.id FROM newsletter_jobs j WHERE snapshot_id='monitoring-auto'
        AND assessment_policy='source-editorial-v1' AND NOT EXISTS
        (SELECT 1 FROM newsletter_stories s WHERE s.job_id=j.id) ORDER BY j.id LIMIT 1""")
    job = saved[0]["id"] if saved else sql("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,
        article_url,raw_content,captured_at,article_captured_at,source_published_at,assessment_policy)
        VALUES (%s,'monitoring-auto','SYNTHETIC automatic source','https://example.test/automatic',
        'https://example.test/automatic','SYNTHETIC saved public health evidence',now(),now(),%s,'source-editorial-v1') RETURNING id""",
        (source, digest.local_today()))[0]["id"]
    with patch.dict(os.environ, {"ASSESSMENT_ENABLED": "true", "TYPESAFE_API_KEY": "synthetic-only", "TYPESAFE_MODEL": "jev-1.13.0"}):
        sql("UPDATE newsletter_sources SET present=true,enabled=true WHERE id=(SELECT source_id FROM newsletter_jobs WHERE id=%s)", (job,))
        sql("UPDATE newsletter_jobs SET available_at=now() WHERE id=%s", (job,))
        sql("UPDATE newsletter_jobs SET captured_at=article_captured_at,available_at=now() WHERE id=%s AND captured_at IS NULL", (job,))
        worker.process_one(job)
        real_assess = assessment.assess
        def assess(row):
            assert row["job_id"] == job
            return real_assess(row, transport=httpx2.MockTransport(lambda request:
                httpx2.Response(200, json=payload(), headers={"content-type": "application/json"})))
        with patch.object(assessment, "assess", side_effect=assess):
            assert assessment.process_assessment()
        sql("UPDATE newsletter_jobs SET available_at=now() WHERE id=%s", (job,))
        assert worker.process_one(job)
        auto_story = sql("SELECT id FROM newsletter_stories WHERE job_id=%s", (job,))[0]["id"]
        assert publication.process_publication(auto_story)
    # Real weekly construction and Ghost creation for the fixture's actual week.
    with patch.dict(os.environ, {"LLM_API_KEY": ""}):
        issue = digest.build_digest(digest.local_today() + timedelta(days=7))
    assert issue["status"] == "delivered"
    # Real outbox transitions, synthetic Buffer only. Activate before enrollment by
    # using an empty baseline fixture, then explicitly enroll this confirmed post.
    real_transport = httpx.HTTPTransport.handle_request
    calls = []
    frozen = {}
    def transport(instance, request):
        if request.url.host == "api.buffer.com":
            body = json.loads(request.content)
            calls.append(body["query"])
            if "createPost" in body["query"]:
                frozen.update(body["variables"]["input"])
                data = {"createPost": {"__typename": "PostActionSuccess", "post": {
                    "id": "synthetic-monitoring-buffer-1", "status": "sending", "externalLink": None}}}
            elif "BufferXPost" in body["query"]:
                data = {"post": {"id": "synthetic-monitoring-buffer-1", "status": "sent", "externalLink": None,
                    "channelId": frozen["channelId"], "text": frozen["text"]}}
            elif "channels(" in body["query"]:
                data = {"channels": [{"id": "smoke-x", "service": "twitter", "organizationId": "smoke-org",
                    "isDisconnected": False, "isLocked": False}]}
            else:
                data = {"account": {"organizations": [{"id": "smoke-org"}]}}
            return httpx.Response(200, json={"data": data})
        if request.url.host == "localhost" and request.url.path.startswith("/content/images/"):
            request = httpx.Request("GET", request.url.copy_with(host="ghost", port=2368), headers={"Host": "localhost:19080"})
        assert request.url.host in ("ghost", "ui", "fixture"), "Unexpected provider request"
        return real_transport(instance, request)
    with patch.dict(os.environ, {"BUFFER_PUBLISHING_ENABLED": "true", "BUFFER_API_KEY": "synthetic-only", "BUFFER_X_CHANNEL_ID": "smoke-x"}), \
            patch.object(httpx.HTTPTransport, "handle_request", transport):
        buffer_x.process_buffer_x()
        buffer_item = api("/api/telegram/fast-track", method="POST", telegram=True,
            payload=supplied | {"message_id": 9011, "url": "https://example.test/monitoring-buffer"})
        api("/api/telegram/fast-track/image", method="POST", telegram=True,
            payload={k: supplied[k] for k in ("bot_id", "telegram_user_id", "telegram_chat_id")} |
            {"message_id": 9012, "source_message_id": 9011, "image_base64": base64.b64encode(PNG).decode(), "image_mime": "image/png"})
        worker.process_one(buffer_item["job_id"], fast_track_only=True)
        buffer_story = sql("SELECT id FROM newsletter_stories WHERE job_id=%s", (buffer_item["job_id"],))[0]["id"]
        publication.process_publication(buffer_story)
        publication.process_published_image(buffer_story)
        sql("UPDATE newsletter_buffer_x_outbox SET available_at=now()+interval '1 day'")
        buffer_x.process_buffer_x()
        accepted = sql("SELECT status,buffer_status,buffer_post_id FROM newsletter_buffer_x_outbox WHERE story_id=%s", (buffer_story,))[0]
        assert accepted["buffer_post_id"] == "synthetic-monitoring-buffer-1", accepted
        sql("UPDATE newsletter_buffer_x_outbox SET available_at=now() WHERE story_id=%s", (buffer_story,))
        buffer_x.process_buffer_x()
    state = {"job_id": item["job_id"], "story_id": story, "automatic_job_id": job,
             "buffer_job_id": buffer_item["job_id"], "buffer_story_id": buffer_story,
             "watch_id": watch, "digest_id": issue["id"], "image_sha256": hashlib.sha256(PNG).hexdigest(),
             "buffer_accepted": dict(accepted), "buffer_requests": len(calls)}
    STATE.write_text(json.dumps(state, default=str))
    report("populated", **state)


def verify():
    import httpx
    from fixture import PNG
    from newsletter import monitoring_verification as verification
    from newsletter.db import connect
    environment()
    state = json.loads(STATE.read_text())
    before = {name: value for name, value in database_manifest().items() if not name.startswith("newsletter_monitoring_")}
    verification.ghost_probe(connect=connect, limit=10)
    verification.source_probe(connect=connect, limit=10)
    detail = api("/monitoring/api/jobs/" + str(state["job_id"]))["data"]
    assert detail["route"] == "telegram-source-v1"
    assert all(s["state"] == "not_applicable" for s in detail["stages"][:3])
    assert detail["ghost_verification"]["status"] == "published"
    assert detail["image_verification"]["receipt_association"] == "verified", detail["image_verification"]
    assert detail["image_verification"]["saved_digest_matches"]
    assert detail["image_verification"]["bytes_verified"] is False
    for branch in ("image_receipts", "weekly", "source_submissions"):
        assert detail["branches"][branch]["items"], branch
    buffer = api("/monitoring/api/jobs/" + str(state["buffer_job_id"]))["data"]
    assert buffer["branches"]["buffer"]["items"][0]["status"] == "sent"
    auto = api("/monitoring/api/jobs/" + str(state["automatic_job_id"]))["data"]
    assert auto["route"] == "source-editorial-v1"
    assert auto["branches"]["assessments"]["items"]
    assert auto["branches"]["assessment_attempts"]["items"]
    assert detail["canonical_timeline"]["items"]
    source = api("/monitoring/api/sources/" + state["watch_id"])["data"]
    assert source["watch_verification"]["paused"] is True
    assert source["watch_verification"]["state_basis"] == "authoritative_watch_detail"
    image_url = sql("SELECT image_url FROM newsletter_publications WHERE story_id=%s", (state["story_id"],))[0]["image_url"]
    from urllib.parse import urlsplit
    response = httpx.get("http://ui:8080" + urlsplit(image_url).path)
    assert response.content == PNG
    for resource in ("overview", "jobs", "sources", "services", "events", "weekly", "assessments", "canonical-events"):
        result = api("/monitoring/api/" + resource)
        assert result["meta"]["coverage"]
        assert result["meta"]["coverage"]["host_loss"] == "unavailable"
        assert "smoke-token" not in json.dumps(result)
    assert before == {name: value for name, value in database_manifest().items() if not name.startswith("newsletter_monitoring_")}
    report("persisted_api_correlations", job=state["job_id"], automatic_job=state["automatic_job_id"], media_sha256=hashlib.sha256(response.content).hexdigest())


def loop():
    """Synthetic liveness only: never imports/calls any workflow processor."""
    from newsletter.monitoring_observations import observe
    control = Path("/home/epinews/monitoring-loop.json")
    Path("/home/epinews/monitoring-loop.pid").write_text(str(os.getpid()))
    while True:
        value = json.loads(control.read_text()) if control.exists() else {}
        now = datetime.now(timezone.utc).isoformat()
        detail = {"thread_state": "alive", "heartbeat_at": now,
                  "execution_state": "running" if value.get("stall") else "idle", "eligible_count": int(bool(value.get("stall")))}
        if value.get("stall"):
            detail["lease_expires_at"] = value["deadline"]
        observe("synthetic_worker", "loop", None, kind="heartbeat", code="loop_supervised", detail=detail)
        if value.get("completed_deadline"):
            observe("synthetic_worker", "loop", "success", code="loop_pass_completed", progress=True,
                    detail=detail | {"completed_deadline": value["completed_deadline"], "last_pass_at": now, "last_success_at": now})
        time.sleep(2)


def host_command(*args, input=None):
    result = subprocess.run(args, input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if result.returncode:
        raise RuntimeError("Command failed: " + " ".join(args[:7]) + " " + result.stderr.decode()[-1000:])
    return result.stdout


def compose(*args, input=None):
    volume_prefix()
    return host_command("docker", "compose", "--env-file", "/dev/null", "-p", "epinews-smoke", "-f",
        str(ROOT / "tests/newsletter/compose.monitoring.yml"), "--profile", "monitoring", *args, input=input)


def host_check():
    prefix = volume_prefix()
    mounts = {"database": {"/var/lib/postgresql/data": "database"},
        "ghost-db": {"/var/lib/mysql": "ghost_mysql"}, "ghost": {"/var/lib/ghost/content": "ghost_content"},
        "changedetection": {"/datastore": "changedetection", "/var/log/epinews-monitor": "renderer_logs"},
        "backend": {"/home/epinews": "smoke_state", "/var/lib/epinews-monitor": "auth_keys",
                    "/var/log/epinews-monitor": "backend_logs"},
        "monitor": {"/var/lib/epinews-monitor": "spool", "/home/epinews": "smoke_state",
                    "/var/lib/monitoring-auth": "auth_keys", **{
                        "/var/log/producers/" + name: name + "_logs" for name in ("backend", "worker", "renderer", "synthetic")}},
        "worker": {"/var/log/epinews-monitor": "worker_logs"}, "ui": {}, "fixture": {}, "browser": {}}
    for service, expected in mounts.items():
        info = json.loads(host_command("docker", "inspect", "epinews-smoke-" + service + "-1"))[0]
        labels = info["Config"]["Labels"]
        assert labels["com.docker.compose.project"] == "epinews-smoke", service
        assert labels["com.docker.compose.project.config_files"] == str(ROOT / "tests/newsletter/compose.monitoring.yml"), service
        for destination, suffix in expected.items():
            assert any(m.get("Name") == prefix + "_" + suffix and m["Destination"] == destination
                       for m in info["Mounts"]), (service, destination)
        assert info["State"]["Running"] == (service != "worker"), (service, info["State"])


def snapshot():
    return json.loads(compose("exec", "-T", "monitor", "python", "/checks/monitoring_fixture.py", "snapshot"))


def records(value, kind):
    return [r["payload"] for r in value["projections"] if r["kind"] == kind]


def wait(check, timeout=130):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = snapshot()
        result = check(value)
        if result:
            return result
        time.sleep(1)
    raise AssertionError("Monitoring condition timed out")


def faults():
    host_check()
    for service, component in (("ghost-db", "mysql"), ("backend", "monitoring_api"), ("ui", "origin"), ("database", "postgres")):
        baseline = snapshot()
        before = {r["incident_id"] for r in records(baseline, "incidents")}
        # Historical unacknowledged gaps cannot replay; test this outage's new IDs.
        previous_pending = {e["event_id"] for e in baseline["events"] if not e["acknowledged"]}
        started = time.time()
        try:
            compose("stop", "-t", "1", service)
            def opening(value):
                return next((i for i in records(value, "incidents") if i["component"] == component
                    and i["incident_id"] not in before and i.get("qualified_at")), None)
            incident = wait(opening)
            detected = time.time() - started
            alert = wait(lambda value: next((a for a in records(value, "alerts") if a["incident_id"] == incident["incident_id"]
                and a["transition"] == "open" and a["state"] == "sent"), None), 60)
            stamp = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
            latency = stamp(alert["attempted_at"]) - stamp(alert["qualified_at"])
            assert 0 <= latency <= 60, latency
            assert detected <= 65, detected
            pending = {e["event_id"] for e in snapshot()["events"] if not e["acknowledged"]} - previous_pending
            if component == "postgres":
                assert pending
                compose("up", "-d", "--no-deps", "--no-build", "--force-recreate", "monitor")
                assert pending <= {e["event_id"] for e in snapshot()["events"]}
        finally:
            compose("start", service)
        wait(lambda value: any(i["incident_id"] == incident["incident_id"] and i["lifecycle"] == "recovered" for i in records(value, "incidents")))
        closing = wait(lambda value: next((a for a in records(value, "alerts") if a["incident_id"] == incident["incident_id"]
            and a["transition"] == "recovered" and a["state"] == "sent"), None), 60)
        openings = [a for a in records(snapshot(), "alerts") if a["incident_id"] == incident["incident_id"] and a["transition"] == "open"]
        assert len(openings) == 1 and openings[0]["attempt_id"] == alert["attempt_id"]
        if component == "postgres":
            wait(lambda value: pending <= {e["event_id"] for e in value["events"] if e["acknowledged"]})
            encoded = json.dumps(sorted(pending)).replace("'", "''")
            count = int(compose("exec", "-T", "database", "psql", "-U", "epinews", "-d", "epinews", "-Atc",
                "SELECT count(*) FROM newsletter_monitoring_events WHERE event_id IN (SELECT jsonb_array_elements_text('" + encoded + "'::jsonb))"))
            assert count == len(pending)
        report("outage", service=service, component=component, detection_seconds=round(detected, 3),
            qualification_to_first_attempt_seconds=latency, incident_id=incident["incident_id"],
            recovery_alert_id=closing["alert_id"], pending_events=len(pending))


def liveness():
    host_check()
    script = "/workspace/tests/newsletter/check_monitoring_acceptance.py"
    def launch():
        compose("exec", "-T", "-d", "-e", "PYTHONPATH=/app:/workspace/tests/newsletter", "backend", "python", script, "loop")
    def control(value):
        compose("exec", "-T", "backend", "python", "-c",
            "from pathlib import Path; import sys; Path('/home/epinews/monitoring-loop.json').write_text(sys.argv[1])", json.dumps(value))
    def kill():
        compose("exec", "-T", "backend", "python", "-c",
            "from pathlib import Path; import os,signal; os.kill(int(Path('/home/epinews/monitoring-loop.pid').read_text()),signal.SIGKILL)")
    def health(value):
        return next((h for h in records(value, "health") if h["component"] == "synthetic_worker" and h.get("heartbeat_trusted")), None)
    # Resume an interrupted synthetic recovery using its exact recorded lease.
    previous = health(snapshot()) or {}
    for work in previous.get("overdue_work", {}).values():
        control({"completed_deadline": work["deadline"]})
        wait(lambda value: not (health(value) or {}).get("overdue_work"), 150)
    prior = {i["incident_id"] for i in records(snapshot(), "incidents")}
    try:
        kill()
    except RuntimeError:
        pass  # No previous synthetic process is required on a fresh run.
    control({})
    launch()
    wait(lambda value: (health(value) or {}).get("heartbeat_at", "") > datetime.fromtimestamp(time.time()-10, timezone.utc).isoformat().replace("+00:00", "Z"))
    wait(lambda value: all(i["lifecycle"] == "recovered" for i in records(value, "incidents")
        if i["component"] == "synthetic_worker" and i["code"] == "heartbeat_missing"))
    started = time.time()
    kill()
    incident = wait(lambda value: next((i for i in records(value, "incidents") if i["component"] == "synthetic_worker"
        and i["incident_id"] not in prior and i["code"] == "heartbeat_missing" and i.get("qualified_at") and i["lifecycle"] == "active"), None), 180)
    report("synthetic_worker_killed", detection_seconds=round(time.time()-started, 3), incident_id=incident["incident_id"])
    launch()
    wait(lambda value: any(i["incident_id"] == incident["incident_id"] and i["lifecycle"] == "recovered" for i in records(value, "incidents")))
    deadline = (datetime.now(timezone.utc) - timedelta(seconds=301)).isoformat()
    control({"stall": True, "deadline": deadline})
    started = time.time()
    stalled = None
    try:
        stalled = wait(lambda value: next((i for i in records(value, "incidents") if i["component"] == "synthetic_worker"
            and i["incident_id"] not in prior and i["code"] == "work_overdue" and i.get("qualified_at") and i["lifecycle"] == "active"), None))
        sample = health(snapshot())
        assert sample["thread_state"] == "alive"
        report("heartbeating_stall", observation_seconds=round(time.time()-started, 3), recorded_deadline=deadline,
            incident_id=stalled["incident_id"], heartbeat_at=sample["heartbeat_at"], synthetic=True)
    finally:
        control({"completed_deadline": deadline})
        try:
            if stalled:
                wait(lambda value: any(i["incident_id"] == stalled["incident_id"] and i["lifecycle"] == "recovered" for i in records(value, "incidents")))
        finally:
            kill()
            compose("exec", "-T", "backend", "python", "-c", "from newsletter.monitoring_observations import observe; "
                "observe('synthetic_worker','loop','expected',code='loop_pass_completed',detail={'execution_state':'disabled'})")
    # No real worker is started and no fixture queue is drained.


def database_manifest():
    from newsletter.db import connect
    from psycopg import sql as pgsql
    with connect() as conn:
        tables = [r["tablename"] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")]
        result = {}
        for table in tables:
            rows = conn.execute(pgsql.SQL("SELECT to_jsonb(t)::text AS row FROM {} t ORDER BY to_jsonb(t)::text").format(pgsql.Identifier(table))).fetchall()
            result[table] = {"rows": len(rows), "sha256": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()}
    return result


def mysql_manifest():
    import pymysql
    with pymysql.connect(host="ghost-db", user="ghost", password="smoke-mysql", database=os.environ.get("MYSQL_RESTORE_DATABASE", "ghost")) as conn:
        with conn.cursor() as cursor:
            cursor.execute("SHOW FULL TABLES WHERE Table_type='BASE TABLE'")
            tables = [row[0] for row in cursor.fetchall()]
            result = {}
            for table in tables:
                cursor.execute("SELECT * FROM `" + table.replace("`", "``") + "`")
                rows = sorted(json.dumps(row, default=str, ensure_ascii=True) for row in cursor.fetchall())
                result[table] = {"rows": len(rows), "sha256": hashlib.sha256(json.dumps(rows).encode()).hexdigest()}
    return result


def file_manifest(directory, *, exclude=()):
    result = {}
    for path in directory.rglob("*"):
        relative = path.relative_to(directory)
        if relative.parts[0] in exclude:
            continue
        if path.is_symlink():
            value = {"symlink": os.readlink(path)}
        elif path.is_file():
            value = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        else:
            value = {"directory": True}
        result[str(relative)] = value
    return result


def restore_files(inputs, target):
    """Cold volume archives + actual offline extraction; no live volume replaced."""
    import sqlite3
    import tarfile
    target.mkdir(parents=True, exist_ok=False)
    with sqlite3.connect((inputs / "spool/monitor.sqlite3").as_uri() + "?mode=ro", uri=True) as original, sqlite3.connect(target / "spool-restored.sqlite3") as restored:
        assert original.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        original.backup(restored)
        assert list(original.iterdump()) == list(restored.iterdump())
        assert restored.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        counts = {row[0]: original.execute('SELECT count(*) FROM "' + row[0].replace('"', '""') + '"').fetchone()[0]
                  for row in original.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    manifests = {}
    for name in FILE_VOLUMES:
        directory = inputs / name
        assert directory.is_dir(), name
        excluded = ("monitoring-backup",) if name == "smoke_state" else ()
        before = file_manifest(directory, exclude=excluded)
        archive = target / (name + ".tar")
        with tarfile.open(archive, "w", dereference=False) as tar:
            tar.add(directory, arcname=name, filter=lambda entry:
                None if excluded and len(Path(entry.name).parts) > 1 and Path(entry.name).parts[1] in excluded else entry)
        restore = target / "restored"
        with tarfile.open(archive) as tar:
            members = tar.getmembers()
            # Native Ghost links can point outside the volume. Restore their
            # text only, after extracting data, so extraction never follows them.
            tar.extractall(restore, members=[entry for entry in members if not entry.issym()], filter="data")
            for entry in members:
                if not entry.issym():
                    continue
                checked = tarfile.data_filter(entry.replace(linkname="."), restore)
                destination = restore / checked.name
                if any((restore / parent).is_symlink() for parent in destination.relative_to(restore).parents):
                    raise tarfile.ExtractError("Snapshot member has a symlink parent")
                destination.symlink_to(entry.linkname)
        assert before == file_manifest(restore / name), name
        assert before == file_manifest(directory, exclude=excluded), (name, "writer changed backup input")
        manifests[name] = {"entries": len(before), "sha256": hashlib.sha256(json.dumps(before, sort_keys=True).encode()).hexdigest(),
                           "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
    result = {"sqlite_counts": counts, "volumes": manifests, "runtime_restore_verified": False}
    (target / "files.json").write_text(json.dumps(result, sort_keys=True))
    return result


def offline_backup():
    """Network-none helper; all application/monitor/CD writers must already be held."""
    os.umask(0o077)
    backup_id = os.environ["MONITORING_BACKUP_ID"]
    assert re.fullmatch(r"[a-f0-9]{32}", backup_id)
    report("offline_file_restore", **restore_files(Path("/backup-input"), Path("/home/epinews/monitoring-backup") / backup_id))


def persistence():
    host_check()
    prefix = volume_prefix()
    backup_id = uuid4().hex
    services = ("monitor", "ui", "backend", "ghost", "changedetection", "fixture")
    try:
        compose("stop", "-t", "5", *services)
        for service in services:
            info = json.loads(host_command("docker", "inspect", "epinews-smoke-" + service + "-1"))[0]
            assert not info["State"]["Running"], service
        before = json.loads(compose("run", "--rm", "--no-deps", "backend", "python",
            "/workspace/tests/newsletter/check_monitoring_acceptance.py", "manifest"))
        dump = compose("exec", "-T", "database", "pg_dump", "-U", "epinews", "-d", "epinews", "-Fc")
        restored = "monitoring_restore_" + uuid4().hex[:12]
        compose("exec", "-T", "database", "createdb", "-U", "epinews", restored)
        compose("exec", "-T", "database", "pg_restore", "-U", "epinews", "-d", restored, "--exit-on-error", input=dump)
        after = json.loads(compose("run", "--rm", "--no-deps", "-e",
            "DATABASE_URL=postgresql://epinews:smoke-postgres@database:5432/" + restored,
            "backend", "python", "/workspace/tests/newsletter/check_monitoring_acceptance.py", "manifest"))
        assert before == after
        mysql_before = json.loads(compose("run", "--rm", "--no-deps", "backend", "python",
            "/workspace/tests/newsletter/check_monitoring_acceptance.py", "mysql-manifest"))
        def mysql(*args, input=None):
            return compose("exec", "-T", "-e", "MYSQL_PWD=smoke-mysql-root", "ghost-db", *args, input=input)
        mysql_dump = mysql("mysqldump", "-uroot", "--single-transaction", "--skip-lock-tables", "--no-tablespaces", "ghost")
        mysql("mysql", "-uroot", "-e", "CREATE DATABASE `" + restored + "`; GRANT ALL ON `" + restored + "`.* TO 'ghost'@'%'")
        mysql("mysql", "-uroot", restored, input=mysql_dump)
        mysql_after = json.loads(compose("run", "--rm", "--no-deps", "-e", "MYSQL_RESTORE_DATABASE=" + restored,
            "backend", "python", "/workspace/tests/newsletter/check_monitoring_acceptance.py", "mysql-manifest"))
        assert mysql_before == mysql_after
        mounts = [item for name in FILE_VOLUMES for item in ("-v", prefix + "_" + name + ":/backup-input/" + name + ":ro")]
        image = json.loads(host_command("docker", "inspect", "epinews-smoke-backend-1"))[0]["Image"]
        # Ghost/CD volumes include files the backend UID cannot read. Only this
        # offline archive helper and private evidence writes run as root.
        restored_files = host_command("docker", "run", "--rm", "--network", "none", "--user", "0:0", "--entrypoint", "python",
            "-e", "MONITORING_BACKUP_ID=" + backup_id, *mounts,
            "-v", prefix + "_smoke_state:/home/epinews", "-v", str(ROOT) + ":/workspace:ro",
            image, "/workspace/tests/newsletter/check_monitoring_acceptance.py", "offline-backup")
        result = {"backup_id": backup_id, "prefix": prefix, "restored_database": restored,
            "postgres": before, "mysql": mysql_before, "files": json.loads(restored_files),
            "pg_dump_sha256": hashlib.sha256(dump).hexdigest(), "mysql_dump_sha256": hashlib.sha256(mysql_dump).hexdigest(),
            "runtime_restore_verified": False, "service_recreation_verified": False}
        # One held-writer backup set; preserve dumps and comparison evidence privately.
        for name, content in (("postgres.dump", dump), ("mysql.sql", mysql_dump), ("result.json", json.dumps(result).encode())):
            compose("run", "--rm", "-T", "--no-deps", "--user", "0:0", "backend", "python", "-c",
                "import sys; from pathlib import Path; Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())",
                "/home/epinews/monitoring-backup/" + backup_id + "/" + name, input=content)
        report("coherent_data_backup_restore", backup_id=backup_id, postgres_tables=len(before), mysql_tables=len(mysql_before),
            file_volumes=list(result["files"]["volumes"]), runtime_restore_verified=False, service_recreation_verified=False)
    finally:
        host_command("docker", "start", *("epinews-smoke-" + service + "-1" for service in
            ("ghost", "changedetection", "fixture", "backend", "ui", "monitor")))


def copy_runtime():
    """Network-none helper: read the retained backup, write fresh clone volumes only."""
    import shutil
    import tarfile
    os.umask(0o077)
    backup_id = os.environ["MONITORING_BACKUP_ID"]
    assert re.fullmatch(r"[a-f0-9]{32}", backup_id)
    backup = Path("/backup-source/monitoring-backup") / backup_id
    result = json.loads((backup / "result.json").read_text())
    assert result["backup_id"] == backup_id
    for name in FILE_VOLUMES:
        source, destination = backup / "restored" / name, Path("/restore") / name
        expected = result["files"]["volumes"][name]
        assert hashlib.sha256((backup / (name + ".tar")).read_bytes()).hexdigest() == expected["archive_sha256"], name
        assert hashlib.sha256(json.dumps(file_manifest(source), sort_keys=True).encode()).hexdigest() == expected["sha256"], name
        assert not any(destination.iterdir()), (name, "clone volume must be empty")
        shutil.copytree(source, destination, symlinks=True, dirs_exist_ok=True)
        assert file_manifest(source) == file_manifest(destination), name
        # data-filtered offline extraction omits ownership; recover native volume
        # UIDs from the trusted archive without traversing any symlink.
        with tarfile.open(backup / (name + ".tar")) as archive:
            for entry in archive:
                relative = Path(entry.name).relative_to(name)
                os.chown(destination / relative, entry.uid, entry.gid, follow_symlinks=False)
    for name, digest in (("postgres.dump", "pg_dump_sha256"), ("mysql.sql", "mysql_dump_sha256")):
        data = (backup / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == result[digest], name
        (Path("/evidence") / name).write_bytes(data)
    (Path("/evidence") / "backup-result.json").write_text(json.dumps(result))
    print(json.dumps(result))


def runtime_reads():
    """GET-only restored backend/Ghost acceptance; never calls a workflow processor."""
    import httpx
    from urllib.parse import urlsplit
    from monitoring_fixture import token
    from newsletter import publication
    state = json.loads(STATE.read_text())
    before = {k: v for k, v in database_manifest().items() if not k.startswith("newsletter_monitoring_")}
    headers = {"Cf-Access-Jwt-Assertion": token()}
    with httpx.Client(timeout=20, trust_env=False) as client:
        def read(path):
            response = client.get("http://backend:8000/monitoring/api/" + path, headers=headers)
            assert response.status_code == 200, (path, response.status_code)
            assert "no-store" in response.headers["cache-control"]
            result = response.json()
            assert result["meta"]["coverage"]["host_loss"] == "unavailable"
            assert "smoke-token" not in json.dumps(result)
            return result["data"]
        assert client.get("http://backend:8000/monitoring/api/overview").status_code == 200
        assert client.get("http://backend:8000/monitoring/api/overview", headers={
            "Cf-Access-Jwt-Assertion": token("expired")}).status_code == 200
        for resource in ("overview", "jobs", "sources", "incidents", "events", "services"):
            read(resource)
        supplied = read("jobs/" + str(state["job_id"]))
        assert supplied["route"] == "telegram-source-v1"
        assert read("jobs/" + str(state["automatic_job_id"]))["route"] == "source-editorial-v1"
        assert read("jobs/" + str(state["buffer_job_id"]))["branches"]["buffer"]["items"][0]["status"] == "sent"
        key = json.loads(Path("/home/epinews/ghost-smoke.json").read_text())["key"]
        ghost_headers = publication.ghost_headers(key, urlsplit(os.environ["GHOST_PUBLIC_URL"]))
        stories = sql("SELECT id FROM newsletter_stories WHERE job_id=ANY(%s) ORDER BY id",
            ([state["job_id"], state["automatic_job_id"], state["buffer_job_id"]],))
        posts = []
        for story in stories:
            row = sql("SELECT ghost_id,image_url,generated_image FROM newsletter_publications WHERE story_id=%s", (story["id"],))[0]
            response = client.get("http://ghost:2368/ghost/api/admin/posts/" + row["ghost_id"] + "/", headers=ghost_headers)
            assert response.status_code == 200, response.status_code
            post = response.json()["posts"][0]
            assert post["id"] == row["ghost_id"]
            if row["image_url"]:
                assert post["feature_image"] == row["image_url"]
                image = client.get("http://ghost:2368" + urlsplit(row["image_url"]).path, headers={"Host": "localhost:19080"})
                assert image.status_code == 200
                assert image.content == bytes(row["generated_image"])
                if story["id"] == state["story_id"]:
                    assert hashlib.sha256(image.content).hexdigest() == state["image_sha256"]
            if post["status"] == "published":
                public = client.get("http://ghost:2368" + urlsplit(post["url"]).path, headers={"Host": "localhost:19080"})
                assert public.status_code == 200, public.status_code
            posts.append({"story_id": story["id"], "ghost_id": post["id"], "status": post["status"],
                          "image_verified": bool(row["image_url"])})
        digest = sql("SELECT ghost_id FROM newsletter_digests WHERE id=%s", (state["digest_id"],))[0]
        issue = client.get("http://ghost:2368/ghost/api/admin/posts/" + digest["ghost_id"] + "/", headers=ghost_headers)
        assert issue.status_code == 200
    assert before == {k: v for k, v in database_manifest().items() if not k.startswith("newsletter_monitoring_")}
    scope = {name: {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(directory).glob("*.py")}
             for name, directory in (("image_modules", "/app/newsletter"), ("checkout_modules", "/workspace/backend/newsletter"))}
    scope["harness_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    scope["monitor_fixture_sha256"] = hashlib.sha256(Path("/workspace/tests/newsletter/monitoring_fixture.py").read_bytes()).hexdigest()
    result = {"posts": posts, "digest_id": state["digest_id"], "digest_ghost_id": digest["ghost_id"],
              "authenticated_api": True, "anonymous_and_expired_rejected": True, "canonical_get_nonmutation": True,
              "source_scope": scope}
    print(json.dumps(result))


def inject_runtime_uncertainty():
    """Synthetic case in a disposable restored spool, never in the original backup."""
    import sqlite3
    from newsletter import monitor
    assert os.environ["MONITORING_RESTORE_SYNTHETIC_UNCERTAINTY"] == "true"
    now = datetime.now(timezone.utc).isoformat()
    incident = "synthetic-runtime-uncertainty-" + uuid4().hex
    alert = {"alert_id": incident + ":open", "incident_id": incident, "transition": "open", "state": "uncertain",
        "detected_at": now, "qualified_at": now, "queued_at": now, "attempted_at": now,
        "next_attempt_at": now, "attempt_id": str(uuid4()), "message_id": None,
        "code": "send_outcome_unknown", "text": "SYNTHETIC restored-spool uncertainty; not original backup evidence."}
    with sqlite3.connect("/spool/monitor.sqlite3") as connection:
        monitor._put(connection, "alerts", alert["alert_id"], alert, now)
    result = {"synthetic": True, "original_backup": False, "alert": alert}
    Path("/evidence/synthetic-uncertainty.json").open("x").write(json.dumps(result))
    audit = Path("/evidence/sender-audit.jsonl")
    audit.touch(exist_ok=False)
    audit.chmod(0o600)
    os.chown(audit, 10001, 10001)
    print(json.dumps(result))


def runtime_monitor():
    """Run the real monitor/synthetic transport with a persistent sender-call audit."""
    from newsletter import monitor
    from monitoring_fixture import main
    scheduler = monitor._scheduler
    def audit(value):
        with Path("/evidence/sender-audit.jsonl").open("a") as stream:
            stream.write(json.dumps(value | {"at": time.time()}) + "\n")
    def audited_scheduler(*args, send, **kwargs):
        audit({"kind": "scheduler_started"})
        def audited_send(text, alert_id):
            audit({"kind": "sender_attempt", "alert_id": alert_id})
            return send(text, alert_id)
        return scheduler(*args, send=audited_send, **kwargs)
    monitor._scheduler = audited_scheduler
    sys.argv = [__file__, "monitor"]
    main()


def runtime_restore():
    """Host mode. Lifecycle is restricted to a fresh restore-only resource namespace."""
    source = volume_prefix()
    backup_id = os.environ["MONITORING_BACKUP_ID"]
    assert re.fullmatch(r"[a-f0-9]{32}", backup_id)
    prefix = "epinews-smoke-monitoring-restore-" + uuid4().hex[:12]
    labels = ("--label", "com.docker.compose.project=epinews-smoke", "--label", "monitoring.restore=" + prefix)
    inspected = {role: json.loads(host_command("docker", "inspect", "epinews-smoke-" + role + "-1"))[0]
                 for role in ("backend", "ghost", "database", "ghost-db")}
    images = {role: info["Image"] for role, info in inspected.items()}
    assert "MONITORING_ENVIRONMENT=epinews-smoke" in inspected["backend"]["Config"]["Env"]
    volumes = {name: prefix + "_" + name for name in (*FILE_VOLUMES, "database", "ghost_mysql", "evidence")}
    containers, helper = [], 0
    script = "/workspace/tests/newsletter/check_monitoring_acceptance.py"
    repository = str(ROOT) + ":/workspace:ro"
    env = {"DATABASE_URL": "postgresql://epinews:smoke-postgres@database:5432/epinews",
        "MONITORING_ENVIRONMENT": "epinews-smoke", "APP_TOKEN": "smoke-runtime-token", "EPINEWS_REQUIRE_AUTH": "true",
        "EPINEWS_TIMEZONE": "Asia/Riyadh", "GHOST_PUBLIC_URL": "http://localhost:19080", "GHOST_API_URL": "http://ghost:2368",
        "GHOST_PUBLISHING_ENABLED": "false", "BUFFER_PUBLISHING_ENABLED": "false", "ASSESSMENT_ENABLED": "false",
        "LLM_API_KEY": "", "IMAGE_API_KEY": "", "TYPESAFE_API_KEY": "", "PYTHONPATH": "/app:/workspace/tests/newsletter",
        "MONITORING_ACCESS_TEAM_DOMAIN": "monitoring-smoke.cloudflareaccess.com", "MONITORING_ACCESS_AUD": "monitoring-smoke",
        "MONITORING_OWNER_EMAIL": "owner@example.test", "MONITORING_ACCESS_TEST_JWKS_FILE": "/auth/jwks.json"}
    def run(role, image, *, environment=None, mounts=(), command=(), detached=False, network="none", extra=(), input=None):
        nonlocal helper
        helper += 1
        name = prefix + "-" + (role if detached else "helper-" + str(helper))
        args = ["docker", "run", "--name", name, *labels, "--network", network,
                *(('-d',) if detached else ('--rm',)), *extra]
        if input is not None:
            args.append("-i")
        for key, value in (environment or {}).items():
            args += ["-e", key + "=" + value]
        for mount in mounts:
            args += ["-v", mount]
        output = host_command(*args, image, *command, input=input)
        if detached:
            containers.append(name)
        return output
    def check(command, *, environment=None):
        return run("check", images["backend"], environment=env | (environment or {}), network=prefix,
            mounts=(repository, volumes["smoke_state"] + ":/home/epinews:ro", volumes["auth_keys"] + ":/auth:ro"),
            command=("python", "-B", script, command), extra=("--user", "0:0"))
    def spool():
        return json.loads(run("snapshot", images["backend"], environment=env | {"MONITORING_SPOOL_PATH": "/spool/monitor.sqlite3"},
            mounts=(repository, volumes["spool"] + ":/spool:ro"), extra=("--user", "0:0"),
            command=("python", "-B", "/workspace/tests/newsletter/monitoring_fixture.py", "snapshot")))
    def ready(command, timeout=120):
        end = time.monotonic() + timeout
        while True:
            try:
                return host_command(*command)
            except RuntimeError:
                if time.monotonic() >= end:
                    raise
                time.sleep(2)
    try:
        assert not host_command("docker", "ps", "-aq", "--filter", "name=" + prefix).strip()
        assert not host_command("docker", "volume", "ls", "-q", "--filter", "name=" + prefix).strip()
        assert not host_command("docker", "network", "ls", "-q", "--filter", "name=" + prefix).strip()
        host_command("docker", "network", "create", "--internal", *labels, prefix)
        for volume in volumes.values():
            host_command("docker", "volume", "create", *labels, volume)
        report("runtime_restore_resources", prefix=prefix, backup_id=backup_id, images=images, volumes=volumes)
        copied = json.loads(run("copy", images["backend"], environment={"MONITORING_BACKUP_ID": backup_id},
            mounts=(repository, source + "_smoke_state:/backup-source:ro", volumes["evidence"] + ":/evidence",
                    *(volumes[name] + ":/restore/" + name for name in FILE_VOLUMES)),
            command=("python", "-B", script, "copy-runtime"), extra=("--user", "0:0")))
        assert copied["prefix"] == source
        run("database", images["database"], detached=True, network=prefix, extra=("--network-alias", "database"),
            environment={"POSTGRES_USER": "epinews", "POSTGRES_PASSWORD": "smoke-postgres", "POSTGRES_DB": "epinews"},
            mounts=(volumes["database"] + ":/var/lib/postgresql/data",))
        run("ghost-db", images["ghost-db"], detached=True, network=prefix, extra=("--network-alias", "ghost-db"),
            environment={"MYSQL_ROOT_PASSWORD": "smoke-mysql-root", "MYSQL_DATABASE": "ghost", "MYSQL_USER": "ghost", "MYSQL_PASSWORD": "smoke-mysql"},
            mounts=(volumes["ghost_mysql"] + ":/var/lib/mysql",))
        ready(("docker", "exec", prefix + "-database", "pg_isready", "-U", "epinews", "-d", "epinews"))
        ready(("docker", "exec", "-e", "MYSQL_PWD=smoke-mysql-root", prefix + "-ghost-db", "mysql", "--protocol=TCP", "-h127.0.0.1", "-uroot", "-e", "SELECT 1"))
        for file, service, command in (("postgres.dump", "database", ("pg_restore", "-U", "epinews", "-d", "epinews", "--exit-on-error")),
                ("mysql.sql", "ghost-db", ("mysql", "-uroot", "ghost"))):
            data = run("dump", images["backend"], mounts=(volumes["evidence"] + ":/evidence:ro",), extra=("--user", "0:0"),
                command=("python", "-B", "-c", "import sys; from pathlib import Path; sys.stdout.buffer.write(Path(sys.argv[1]).read_bytes())", "/evidence/" + file))
            host_command("docker", "exec", "-i", "-e", "MYSQL_PWD=smoke-mysql-root", prefix + "-" + service, *command, input=data)
        assert json.loads(check("manifest")) == copied["postgres"]
        assert json.loads(check("mysql-manifest")) == copied["mysql"]
        baseline = spool()
        synthetic = None
        if os.environ.get("MONITORING_RESTORE_SYNTHETIC_UNCERTAINTY") == "true":
            synthetic = json.loads(run("uncertainty", images["backend"],
                environment=env | {"MONITORING_RESTORE_SYNTHETIC_UNCERTAINTY": "true"},
                mounts=(repository, volumes["spool"] + ":/spool", volumes["evidence"] + ":/evidence"),
                command=("python", "-B", script, "inject-runtime-uncertainty"), extra=("--user", "0:0")))
        ghost_mounts = [m["Source"] + ":" + m["Destination"] + ":ro" for m in inspected["ghost"]["Mounts"] if m["Type"] == "bind"]
        ghost_env = {key: value for key, value in (entry.split("=", 1) for entry in inspected["ghost"]["Config"]["Env"])
                     if key.startswith(("database__", "mail__", "security__", "logging__", "portal__")) or key in ("NODE_ENV", "url")}
        ghost_env.update(database__connection__host="ghost-db", database__connection__database="ghost", APP_TOKEN="smoke-runtime-token")
        run("ghost", images["ghost"], detached=True, network=prefix,
            extra=("--network-alias", "ghost", "--entrypoint", "/bin/sh"), environment=ghost_env,
            mounts=(*ghost_mounts, volumes["ghost_content"] + ":/var/lib/ghost/content"),
            command=("/opt/smoke-branding/entrypoint.sh", "node", "current/index.js"))
        run("backend", images["backend"], detached=True, network=prefix, extra=("--network-alias", "backend"), environment=env,
            mounts=(volumes["auth_keys"] + ":/auth:ro",), command=("python", "-B", "-m", "uvicorn", "newsletter.app:app", "--host", "0.0.0.0", "--port", "8000"))
        ready(("docker", "exec", prefix + "-backend", "python", "-B", "-c",
               "import urllib.request; urllib.request.urlopen('http://localhost:8000/health',timeout=3)"))
        ready(("docker", "exec", prefix + "-ghost", "node", "-e",
               "require('http').get('http://localhost:2368/ghost/api/admin/site/',{headers:{Host:'localhost:19080'}},r=>{r.resume();process.exit(r.statusCode===200?0:1)}).on('error',()=>process.exit(1))"))
        reads = json.loads(check("runtime-reads"))
        source_parity = reads["source_scope"]["image_modules"] == reads["source_scope"]["checkout_modules"]
        if os.environ.get("MONITORING_RESTORE_REQUIRE_SOURCE_PARITY") == "true":
            assert source_parity, "Restore image must match every checkout newsletter module"
        run("monitor", images["backend"], detached=True, network=prefix,
            environment=env | {"MONITORING_SPOOL_PATH": "/spool/monitor.sqlite3", "MONITORING_PROBES": "[]",
                "MONITORING_TELEGRAM_ENABLED": "true", "MONITORING_TELEGRAM_BOT_TOKEN": "synthetic-only", "MONITORING_TELEGRAM_CHAT_ID": "-1"},
            mounts=(repository, volumes["spool"] + ":/spool", *((volumes["evidence"] + ":/evidence",) if synthetic else ())),
            command=(("python", "-B", script, "runtime-monitor") if synthetic else
                     ("python", "-B", "/workspace/tests/newsletter/monitoring_fixture.py", "monitor")))
        time.sleep(8)
        prior_restart = spool()
        host_command("docker", "restart", "-t", "3", prefix + "-monitor")
        time.sleep(8)
        after = spool()
        for sample in (prior_restart, after):
            alerts = {a["alert_id"]: a for a in records(sample, "alerts")}
            for original in records(baseline, "alerts"):
                current = alerts[original["alert_id"]]
                if original["state"] in ("sent", "uncertain", "sending"):
                    assert current["attempt_id"] == original["attempt_id"]
                    assert current["state"] == ("uncertain" if original["state"] == "sending" else original["state"])
            assert {e["event_id"] for e in baseline["events"]} <= {e["event_id"] for e in sample["events"]}
        if synthetic:
            alert = synthetic["alert"]
            for sample in (prior_restart, after):
                current = next(a for a in records(sample, "alerts") if a["alert_id"] == alert["alert_id"])
                assert (current["state"], current["attempt_id"], current["attempted_at"]) == (
                    "uncertain", alert["attempt_id"], alert["attempted_at"])
            audit = json.loads(run("audit", images["backend"], mounts=(volumes["evidence"] + ":/evidence:ro",),
                extra=("--user", "0:0"), command=("python", "-B", "-c",
                    "import json; from pathlib import Path; print(json.dumps([json.loads(line) for line in Path('/evidence/sender-audit.jsonl').read_text().splitlines()]))")))
            synthetic["scheduler_starts"] = sum(entry["kind"] == "scheduler_started" for entry in audit)
            synthetic["sender_attempts"] = sum(entry.get("alert_id") == alert["alert_id"] for entry in audit)
            assert synthetic["scheduler_starts"] == 2
            assert synthetic["sender_attempts"] == 0
            synthetic["restart_preserved"] = True
        info = {name: json.loads(host_command("docker", "inspect", name))[0] for name in containers}
        assert all(value["State"]["Running"] for value in info.values())
        result = {"prefix": prefix, "backup_id": backup_id, "images": images, "volumes": volumes,
            "containers": {name: value["Id"] for name, value in info.items()}, "network": prefix,
            "postgres_tables": len(copied["postgres"]), "mysql_tables": len(copied["mysql"]), "file_volumes": len(FILE_VOLUMES),
            "runtime_restore_verified": True, "reads": reads, "spool_events_preserved": len(baseline["events"]),
            "alert_identities_preserved": len(records(baseline, "alerts")),
            "uncertain_alerts_present": sum(a["state"] in ("uncertain", "sending") for a in records(baseline, "alerts")),
            "synthetic_uncertainty": synthetic, "source_parity_verified": source_parity,
            "monitor_restart_verified": True, "probes_disabled": True, "worker_started": False}
        run("evidence", images["backend"], mounts=(volumes["evidence"] + ":/evidence",), extra=("--user", "0:0"),
            command=("python", "-B", "-c", "import sys; from pathlib import Path; p=Path('/evidence/runtime-result.json'); p.open('xb').write(sys.stdin.buffer.read())"),
            input=json.dumps(result).encode())
        report("runtime_restore", **{k: v for k, v in result.items() if k != "reads"}, posts=reads["posts"])
    finally:
        if containers:
            host_command("docker", "stop", "-t", "5", *containers)


def self_check():
    """Stdlib-only scratch checks: no Docker commands, runtime fixtures or network."""
    import sqlite3
    import tempfile
    prefix = "epinews-smoke-monitoring-self-check-r2"
    with patch.dict(os.environ, {"MONITORING_SMOKE_VOLUME_PREFIX": prefix}):
        assert volume_prefix() == prefix
        for invalid in ("", "epinews", "epinews-smoke-monitoring-../escape"):
            with patch.dict(os.environ, {"MONITORING_SMOKE_VOLUME_PREFIX": invalid}):
                try:
                    volume_prefix()
                except ValueError:
                    pass
                else:
                    raise AssertionError(invalid)
        def inspect(*args):
            assert args[:2] == ("docker", "inspect")
            service = args[2].removeprefix("epinews-smoke-").removesuffix("-1")
            # The fake mount inventory intentionally covers every required suffix;
            # a second run proves the destination check rejects a wrong attachment.
            destinations = {"database": "/var/lib/postgresql/data", "ghost_mysql": "/var/lib/mysql",
                "ghost_content": "/var/lib/ghost/content", "changedetection": "/datastore",
                "spool": "/var/lib/epinews-monitor", "smoke_state": "/home/epinews"}
            mounts = [{"Name": prefix + "_" + suffix, "Destination": destination} for suffix, destination in destinations.items()]
            mounts += [{"Name": prefix + "_auth_keys", "Destination": destination}
                       for destination in ("/var/lib/epinews-monitor", "/var/lib/monitoring-auth")]
            mounts += [{"Name": prefix + "_" + name + "_logs", "Destination": "/var/log/producers/" + name}
                       for name in ("backend", "worker", "renderer", "synthetic")]
            mounts += [{"Name": prefix + "_" + name + "_logs", "Destination": "/var/log/epinews-monitor"}
                       for name in ("backend", "worker", "renderer")]
            return json.dumps([{"Config": {"Labels": {"com.docker.compose.project": "epinews-smoke",
                "com.docker.compose.project.config_files": str(ROOT / "tests/newsletter/compose.monitoring.yml")}},
                "State": {"Running": service != "worker"}, "Mounts": mounts}]).encode()
        with patch(__name__ + ".host_command", side_effect=inspect):
            host_check()
        def wrong_mount(*args):
            info = json.loads(inspect(*args))
            for mount in info[0]["Mounts"]:
                if mount["Name"] == prefix + "_smoke_state":
                    mount["Destination"] = "/wrong"
            return json.dumps(info).encode()
        with patch(__name__ + ".host_command", side_effect=wrong_mount):
            try:
                host_check()
            except AssertionError:
                pass
            else:
                raise AssertionError("Wrong mount destination accepted")
        commands = []
        def interrupted(*args, **kwargs):
            commands.append(args)
            if args[0] == "stop":
                raise RuntimeError("synthetic interruption")
        with patch(__name__ + ".host_check"), patch(__name__ + ".compose", side_effect=interrupted), \
                patch(__name__ + ".host_command", side_effect=lambda *args: commands.append(args)):
            try:
                persistence()
            except RuntimeError as error:
                assert str(error) == "synthetic interruption"
            else:
                raise AssertionError("Interruption was suppressed")
        assert commands[-1] == ("docker", "start", *("epinews-smoke-" + service + "-1" for service in
            ("ghost", "changedetection", "fixture", "backend", "ui", "monitor")))
    with tempfile.TemporaryDirectory() as temporary:
        inputs = Path(temporary) / "inputs"
        for name in FILE_VOLUMES:
            directory = inputs / name
            directory.mkdir(parents=True)
            (directory / "evidence").write_bytes(b"synthetic preserved bytes")
        with sqlite3.connect(inputs / "spool/monitor.sqlite3") as db:
            db.executescript("CREATE TABLE events(id TEXT); INSERT INTO events VALUES ('pending');"
                "CREATE TABLE cursors(id TEXT); INSERT INTO cursors VALUES ('offset');"
                "CREATE TABLE projections(id TEXT); INSERT INTO projections VALUES ('uncertain-alert');")
        outside = Path(temporary) / "outside"
        outside.mkdir()
        (outside / "sentinel").write_bytes(b"must not be read into archive or overwritten")
        themes = inputs / "ghost_content/themes"
        themes.mkdir()
        (themes / "casper").symlink_to(outside, target_is_directory=True)
        (themes / "absolute-file").symlink_to(outside / "sentinel")
        (themes / "relative").symlink_to("../../../outside")
        outside_before = file_manifest(outside)
        target = inputs / "smoke_state/monitoring-backup/test"
        result = restore_files(inputs, target)
        assert result["sqlite_counts"] == {"events": 1, "cursors": 1, "projections": 1}
        assert set(result["volumes"]) == set(FILE_VOLUMES)
        assert not (target / "restored/smoke_state/monitoring-backup").exists()
        restored_themes = target / "restored/ghost_content/themes"
        for name in ("casper", "absolute-file", "relative"):
            assert (restored_themes / name).is_symlink()
            assert os.readlink(restored_themes / name) == os.readlink(themes / name)
        import tarfile
        with tarfile.open(target / "ghost_content.tar") as tar:
            assert tar.getmember("ghost_content/themes/casper").issym()
            assert tar.getmember("ghost_content/themes/absolute-file").issym()
            assert not any(entry.name.startswith("ghost_content/themes/casper/") for entry in tar)
        assert outside_before == file_manifest(outside)
        try:
            restore_files(inputs, target)
        except FileExistsError:
            pass
        else:
            raise AssertionError("Existing backup overwritten")
    report("harness_self_check", prefix_and_mounts=True, sqlite_and_volume_restore=True,
        symlinks_preserved_without_following=True, runtime_acceptance=False)


if __name__ == "__main__":
    if sys.argv[1] == "manifest":
        print(json.dumps(database_manifest()))
    elif sys.argv[1] == "mysql-manifest":
        print(json.dumps(mysql_manifest()))
    else:
        {"seed": seed, "verify": verify, "loop": loop, "faults": faults, "liveness": liveness,
         "offline-backup": offline_backup, "persistence": persistence, "self-check": self_check,
         "preflight": host_check, "runtime-restore": runtime_restore, "copy-runtime": copy_runtime,
         "runtime-reads": runtime_reads, "inject-runtime-uncertainty": inject_runtime_uncertainty,
         "runtime-monitor": runtime_monitor}[sys.argv[1]]()
