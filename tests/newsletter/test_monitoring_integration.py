"""Built-image integration/HTTP checks; host --outage exercises standalone smoke."""
import contextlib
import base64
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import urlencode
from unittest.mock import patch

def outage_checks():
    """Host-only: python3 tests/newsletter/test_monitoring_integration.py --outage.

    Requires the already-running standalone stack and explicit fresh volume prefix.
    Two real stop/recovery cycles; always restores PostgreSQL, never deletes volumes.
    """
    root = Path(__file__).resolve().parents[2]
    prefix = os.environ["MONITORING_SMOKE_VOLUME_PREFIX"]
    assert prefix.startswith("epinews-smoke-monitoring-")
    compose = ["docker", "compose", "--env-file", "/dev/null", "-p", "epinews-smoke",
        "-f", str(root / "tests/newsletter/compose.monitoring.yml"), "--profile", "monitoring"]
    def run(*args):
        return subprocess.check_output(args, cwd=root, text=True, stderr=subprocess.PIPE, timeout=40).strip()
    def command(*args):
        return run(*compose, *args)
    for service, volume in (("database", "database"), ("monitor", "spool")):
        info = json.loads(run("docker", "inspect", "epinews-smoke-" + service + "-1"))[0]
        assert info["Config"]["Labels"]["com.docker.compose.project.config_files"] == str(root / "tests/newsletter/compose.monitoring.yml")
        assert any(mount.get("Name") == prefix + "_" + volume for mount in info["Mounts"])
    def pg_scalar(statement):
        return command("exec", "-T", "database", "psql", "--no-psqlrc", "-U", "epinews", "-d", "epinews", "-Atc", statement)
    def snapshot():
        return json.loads(command("exec", "-T", "monitor", "python", "/checks/monitoring_fixture.py", "snapshot"))
    def wait(check, timeout=100):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            current = snapshot()
            if check(current):
                return current
            time.sleep(1)
        raise AssertionError("Monitoring condition timed out")
    def records(value, kind):
        return [r["payload"] for r in value["projections"] if r["kind"] == kind]
    def stamp(value):
        from datetime import datetime
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    results = []
    for cycle in range(2):
        before = snapshot()
        prior = {r["incident_id"] for r in records(before, "incidents")}
        started = time.time()
        try:
            command("stop", "-t", "1", "database")
            def opening(value):
                return [r for r in records(value, "incidents") if r["component"] == "postgres"
                    and r["incident_id"] not in prior and r.get("qualified_at") and r["attempt_count"] >= 2]
            qualified = wait(opening)
            incident = opening(qualified)[0]
            identity = incident["incident_id"]
            sent = wait(lambda s: any(a["incident_id"] == identity and a["transition"] == "open" and a["state"] == "sent"
                for a in records(s, "alerts")), 60)
            alert = next(a for a in records(sent, "alerts") if a["incident_id"] == identity and a["transition"] == "open")
            latency = stamp(alert["attempted_at"]) - stamp(alert["qualified_at"])
            assert 0 <= latency <= 60, latency
            pending_ids = {e["event_id"] for e in sent["events"] if not e["acknowledged"]}
            assert pending_ids, "Outage must persist unacknowledged SQLite events"
            command("up", "-d", "--no-deps", "--no-build", "--force-recreate", "monitor")
            recreated = snapshot()
            assert pending_ids <= {e["event_id"] for e in recreated["events"]}
            assert any(a["alert_id"] == alert["alert_id"] and a["state"] == "sent" for a in records(recreated, "alerts"))
        finally:
            command("start", "database")
        restored = time.time()
        recovered = wait(lambda s: any(i["incident_id"] == identity and i["lifecycle"] == "recovered"
            for i in records(s, "incidents")), 100)
        replayed = wait(lambda s: all(e["acknowledged"] for e in s["events"] if e["event_id"] in pending_ids), 100)
        closing = wait(lambda s: any(a["incident_id"] == identity and a["transition"] == "recovered" and a["state"] == "sent"
            for a in records(s, "alerts")), 60)
        # Exactly one opening transport barrier remains after recreation and replay.
        openings = [a for a in records(closing, "alerts") if a["incident_id"] == identity and a["transition"] == "open"]
        assert len(openings) == 1 and openings[0]["attempt_id"] == alert["attempt_id"]
        encoded_ids = json.dumps(sorted(pending_ids)).replace("'", "''")
        persisted = int(pg_scalar("SELECT count(*) FROM newsletter_monitoring_events WHERE event_id IN "
            "(SELECT jsonb_array_elements_text('" + encoded_ids + "'::jsonb))"))
        assert persisted == len(pending_ids), (persisted, len(pending_ids))
        results.append({"cycle": cycle + 1, "stopped_at": started, "restored_at": restored,
            "incident_id": identity, "failed_attempts": incident["attempt_count"],
            "qualified_at": incident["qualified_at"], "attempted_at": alert["attempted_at"],
            "qualification_to_send_seconds": latency, "outage_pending_events": len(pending_ids),
            "postgres_replayed_events": persisted,
            "recovered_observed_at": recovered["at"], "replay_observed_at": replayed["at"]})
        print(json.dumps(results[-1]), flush=True)
    print(json.dumps({"outage_cycles": results, "live_telegram": False}), flush=True)


if __name__ == "__main__" and sys.argv[1:] == ["--outage"]:
    outage_checks()
    sys.exit(0)

from fastapi.testclient import TestClient
import monitoring_fixture


class MonitoringIntegrationTests(unittest.TestCase):
    def test_script_launcher_imports_app_package(self):
        self.assertIn("/app", os.environ.get("PYTHONPATH", "").split(os.pathsep))
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, monitoring_fixture.__file__, "monitor"],
                env=os.environ | {"MONITORING_ENVIRONMENT": "epinews-smoke",
                    "MONITORING_ACCESS_TEST_JWKS_FILE": directory + "/jwks.json",
                    "MONITORING_SPOOL_PATH": directory + "/spool.sqlite3", "MONITORING_PROBES": "invalid"},
                capture_output=True, text=True, timeout=10)
            self.assertNotIn("ModuleNotFoundError", result.stderr)
            self.assertIn("JSONDecodeError", result.stderr)

    def test_real_app_mount_and_synthetic_signing_fixture(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "APP_TOKEN": "smoke-token", "EPINEWS_REQUIRE_AUTH": "true",
            "MONITORING_ENVIRONMENT": "epinews-smoke",
            "MONITORING_ACCESS_TEAM_DOMAIN": "monitoring-smoke.cloudflareaccess.com",
            "MONITORING_ACCESS_AUD": "monitoring-smoke",
            "MONITORING_OWNER_EMAIL": "owner@example.test",
            "MONITORING_ACCESS_TEST_JWKS_FILE": str(Path(directory) / "jwks.json"),
        }):
            with patch("sys.argv", ["fixture", "keys"]):
                monitoring_fixture.main()
                original = (Path(directory) / "signing.pem").read_bytes()
                monitoring_fixture.main()
                self.assertEqual(original, (Path(directory) / "signing.pem").read_bytes())
            output = io.StringIO()
            with patch("sys.argv", ["fixture", "token"]), contextlib.redirect_stdout(output):
                monitoring_fixture.main()
            from newsletter.app import app
            # No lifespan: this test must never initialize a real database.
            client = TestClient(app)
            headers = {"Cf-Access-Jwt-Assertion": output.getvalue().strip()}
            for path, expected in [("/monitoring/api/auth", 204), ("/monitoring/api/unknown", 404)]:
                for credentials, status in [({}, 401), ({"Authorization": "Bearer smoke-token"}, 401), (headers, expected)]:
                    response = client.get(path, headers=credentials)
                    self.assertEqual(response.status_code, status, response.text)
                    self.assertIn("no-store", response.headers["Cache-Control"])
            response = client.post("/monitoring/api/jobs/1/retry", headers=headers)
            self.assertEqual(response.status_code, 405)
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertEqual(client.get("/api/sources", headers=headers).status_code, 401)

    def test_monitor_fixture_uses_synthetic_sender(self):
        from newsletter import monitor
        import httpx
        original_client = httpx.Client
        def scheduler(*args, send, **kwargs):
            result = send("synthetic incident", "synthetic-alert")
            self.assertEqual(result["outcome"], "sent")
            self.assertEqual(result["message_id"], 1)
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "MONITORING_ENVIRONMENT": "epinews-smoke",
            "MONITORING_ACCESS_TEST_JWKS_FILE": str(Path(directory) / "jwks.json"),
            "MONITORING_SPOOL_PATH": str(Path(directory) / "spool.sqlite3"),
            "MONITORING_PROBES": "[]", "MONITORING_TELEGRAM_BOT_TOKEN": "synthetic-only",
            "MONITORING_TELEGRAM_CHAT_ID": "-1",
        }), patch.object(monitor, "_scheduler", scheduler), patch("sys.argv", ["fixture", "monitor"]):
            try:
                monitoring_fixture.main()
            finally:
                httpx.Client = original_client


@unittest.skipUnless(os.getenv("MONITORING_TEST_ORIGIN"), "Set MONITORING_TEST_ORIGIN for standalone smoke HTTP checks")
class MonitoringHTTPTests(unittest.TestCase):
    """Run with MONITORING_TEST_ORIGIN=http://ui:8080 inside the standalone backend.

    GET-only checks: real nginx, real JWT verification and actual PostgreSQL reads.
    These tests never start services, change database rows or contact Telegram.
    """
    @classmethod
    def setUpClass(cls):
        import httpx
        cls.client = httpx.Client(base_url=os.environ["MONITORING_TEST_ORIGIN"],
            timeout=12, follow_redirects=False, trust_env=False)
        cls.owner = {"Cf-Access-Jwt-Assertion": monitoring_fixture.token()}

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

    def get(self, path, expected=200, headers=None):
        response = self.client.get(path, headers=self.owner if headers is None else headers)
        self.assertEqual(response.status_code, expected, path + ": " + response.text[:300])
        self.assertIn("no-store", response.headers.get("cache-control", ""), path)
        self.assertIn("no-store", response.headers.get("cdn-cache-control", ""), path)
        return response

    def test_shell_assets_deep_links_and_api_authentication(self):
        shell = self.get("/monitoring/")
        self.assertIn("text/html", shell.headers["content-type"])
        assets = re.findall(r'(?:src|href)="(/monitoring/[^"?#]+\.(?:js|css))', shell.text)
        self.assertTrue(assets, "Built shell must expose actual JS/CSS assets")
        paths = ["/monitoring", "/monitoring/", "/monitoring/jobs/1", "/monitoring/incidents/example",
            "/monitoring/sources/example", "/monitoring/services", *assets,
            "/monitoring/api/auth", "/monitoring/api/overview", "/monitoring/api/unknown"]
        for variant, status in [(None, 401), ("expired", 401), ("wrong-audience", 401), ("other-owner", 403)]:
            credentials = {} if variant is None else {"Cf-Access-Jwt-Assertion": monitoring_fixture.token(variant)}
            for path in paths:
                with self.subTest(variant=variant, path=path):
                    self.get(path, status, credentials)
        for path in paths:
            expected = 308 if path == "/monitoring" else 204 if path.endswith("/auth") else 404 if path.endswith("/unknown") else 200
            self.get(path, expected)
        for path in assets:
            asset = self.get(path)
            self.assertNotIn("text/html", asset.headers["content-type"])
            self.assertIn("text/css" if path.endswith(".css") else "javascript", asset.headers["content-type"])
        signed = self.owner["Cf-Access-Jwt-Assertion"].split(".")
        signed[2] = ("A" if signed[2][0] != "A" else "B") + signed[2][1:]
        self.get("/monitoring/api/auth", 401, {"Cf-Access-Jwt-Assertion": ".".join(signed)})
        self.get("/monitoring/api/auth", 401, {"Authorization": "Bearer smoke-token"})

    def test_actual_api_resources_and_cursor_validation(self):
        for name in ("overview", "services", "sources", "jobs", "incidents", "events", "alerts",
                "weekly", "assessments", "assessment-attempts", "legacy-assessments", "source-submissions", "canonical-events"):
            with self.subTest(resource=name):
                body = self.get("/monitoring/api/" + name).json()
                self.assertIn("data", body)
                self.assertIn("coverage", body["meta"])
        self.get("/monitoring/api/events?cursor=invalid", 422)
        self.get("/monitoring/api/events?limit=0", 422)
        self.get("/monitoring/api/events?limit=1&limit=2", 422)
        page = self.get("/monitoring/api/events?limit=1").json()
        cursor = page["data"]["next_cursor"]
        self.assertTrue(cursor, "Start real monitor and wait for at least two replayed events")
        following = self.get("/monitoring/api/events?" + urlencode({"limit": 1, "cursor": cursor})).json()
        self.assertNotEqual(page["data"]["items"][0]["event_id"], following["data"]["items"][0]["event_id"])
        self.get("/monitoring/api/events?" + urlencode({"component": "postgres", "cursor": cursor}), 422)
        self.get("/monitoring/api/incidents?" + urlencode({"cursor": cursor}), 422)
        expired = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        expired["as_of"] = "2000-01-01T00:00:00Z"
        encoded = base64.urlsafe_b64encode(json.dumps(expired).encode()).decode().rstrip("=")
        self.get("/monitoring/api/events?" + urlencode({"cursor": encoded}), 410)


if __name__ == "__main__":
    unittest.main()
