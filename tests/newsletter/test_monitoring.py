"""Run in disposable epinews-smoke Docker; TEST_DATABASE_URL must be synthetic.

SQL checks initialize the canonical schema in a disposable PostgreSQL schema.
"""

import base64
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from newsletter import db, monitoring as api, monitoring_events as events
from newsletter.monitor import initialize_projection_schema


def event(identity, when, **overrides):
    return {"schema_version": 1, "event_id": identity, "occurred_at": api._stamp(when),
        "component": "generation", "operation": "generate", "operation_id": identity,
        "attempt_id": identity, "kind": "outcome", "outcome": "failure", "severity": "error",
        "code": "generation_failed", "summary": "Generation failed.", "scope": {"kind": "global", "id": "test"},
        "instance_id": "fixture", "version": None, "references": {},
        "retry": {"state": "scheduled", "attempt": 1, "next_at": None}, "detail": {}, **overrides}


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "MONITORING_ENVIRONMENT": "epinews-smoke", "MONITORING_PUBLIC_ORIGIN": "http://testserver",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        app = FastAPI()
        app.include_router(api.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def headers(self, **claims):
        return {}

    def test_monitoring_is_public_without_access_configuration(self):
        for headers in ({}, {"Cf-Access-Jwt-Assertion": "invalid"}, {"Authorization": "Bearer invalid"}):
            with self.subTest(headers=list(headers)), patch.dict(os.environ, {
                    "MONITORING_ACCESS_TEAM_DOMAIN": "", "MONITORING_ACCESS_AUD": ""}):
                response = self.client.get("/monitoring/api/auth", headers=headers)
                self.assertEqual(response.status_code, 204, response.text)
                self.assertEqual(response.headers["cache-control"], "private, no-store")
                self.assertEqual(response.headers["cdn-cache-control"], "no-store")

    def test_redaction_precedes_truncation_and_checks_encoded_url_paths(self):
        secret = "sensitive/value+with spaces"
        with patch.dict(os.environ, {"TEST_API_KEY": secret}):
            value = api._safe_text("x" * 500 + secret, 512)
            self.assertNotIn("sensitive", value)
            for path in (secret, api.quote(secret, safe=""), api.quote(api.quote(secret, safe=""), safe="")):
                self.assertIsNone(api._safe_url("https://example.test/" + path))
            self.assertEqual(api._safe_url("https://example.test/article?token=secret"), "https://example.test/article")

    def test_history_default_is_optional_offset_aware_and_detail_unfiltered(self):
        cutoff = "2026-10-24T03:00:00+03:00"
        now = datetime(2026, 10, 24, 1, tzinfo=timezone.utc)
        with patch.object(api, "_coverage"), patch.object(api, "_list", return_value={"items": [{"event_id": "old"}]}) as listing:
            with patch.dict(os.environ, {"MONITORING_HISTORY_FROM": ""}):
                self.assertIsNone(api.read_monitoring(None, "events", now=now)["meta"]["default_history_from"])
                self.assertEqual(listing.call_args.args[2], {})
            with patch.dict(os.environ, {"MONITORING_HISTORY_FROM": cutoff}):
                result = api.read_monitoring(None, "events", now=now)
                self.assertEqual(result["meta"]["default_history_from"], cutoff)
                self.assertEqual(result["meta"]["range"]["from"], "2026-10-24T00:00:00Z")
                self.assertEqual(listing.call_args.args[2], {"from": "2026-10-24T00:00:00Z"})
                older = {"from": "2026-10-01T00:00:00Z"}
                api.read_monitoring(None, "events", filters=older, now=now)
                self.assertEqual(listing.call_args.args[2], older)
                detail = api.read_monitoring(None, "events", record_id="old", now=now)
                self.assertEqual(detail["data"]["event_id"], "old")
                self.assertEqual(listing.call_args.args[2], {})
            for invalid in ("2026-10-24T00:00:00", "bad-date"):
                with patch.dict(os.environ, {"MONITORING_HISTORY_FROM": invalid}), self.assertRaises(HTTPException):
                    api.read_monitoring(None, "events", now=now)

    def test_unknown_resources_are_json_and_no_store(self):
        response = self.client.get("/monitoring/api/no-such-path", headers=self.headers())
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"], "not_found")
        self.assertEqual(response.headers["cache-control"], "private, no-store")

    def test_no_workflow_write_routes(self):
        for route in api.router.routes:
            self.assertTrue(route.endpoint is api.reject_route or route.methods <= {"GET"}
                            or (route.path == "/monitoring/api/telemetry" and route.methods == {"POST"}))
        for method in ("post", "put", "patch", "delete"):
            response = getattr(self.client, method)("/monitoring/api/jobs/1", headers=self.headers())
            self.assertEqual(response.status_code, 405)
            self.assertEqual(response.headers["cache-control"], "private, no-store")

    def test_database_unavailable_is_not_successful_empty(self):
        with patch.object(api, "connect", side_effect=psycopg.OperationalError("password=DO-NOT-LEAK")):
            response = self.client.get("/monitoring/api/jobs", headers=self.headers())
        self.assertEqual(response.status_code, 503)
        result = response.json()
        self.assertIsNone(result["data"])
        self.assertEqual(result["meta"]["freshness"]["state"], "unknown")
        self.assertEqual(result["meta"]["coverage"]["host_loss"], "unavailable")
        self.assertNotIn("DO-NOT-LEAK", response.text)

    def test_telemetry_only_safe_same_origin_json_with_truthful_durability(self):
        body = {"event_id": str(uuid4()), "occurred_at": api._stamp(datetime.now(timezone.utc)),
                "kind": "render", "code": "render_failed", "route": "/monitoring/jobs/:id", "request_id": None}
        headers = self.headers() | {"Origin": "http://testserver"}
        with patch.object(api, "record_event", return_value="logged") as record:
            response = self.client.post("/monitoring/api/telemetry", headers=headers, json=body)
            self.assertEqual(response.status_code, 202, response.text)
            self.assertEqual(response.json()["durability"], "logged")
            self.assertEqual(record.call_args.args[0]["component"], "dashboard")
            self.assertEqual(self.client.post("/monitoring/api/telemetry", headers=self.headers(), json=body).status_code, 403)
            self.assertEqual(self.client.post("/monitoring/api/telemetry", headers=headers | {"Origin": "https://evil.test"}, json=body).status_code, 403)
            for invalid in (body | {"stack": "secret"}, body | {"route": "/monitoring/?token=secret"},
                            body | {"route": "/monitoring/api/telemetry"}, body | {"code": "https://private-provider/key"}):
                self.assertEqual(self.client.post("/monitoring/api/telemetry", headers=headers, json=invalid).status_code, 422)
            self.assertEqual(record.call_count, 1)
        with patch.object(api, "record_event", return_value="dropped"):
            self.assertEqual(self.client.post("/monitoring/api/telemetry", headers=headers, json=body).status_code, 503)
        response = self.client.post("/monitoring/api/telemetry", headers=headers | {"Content-Type": "application/json"}, content="x" * 4097)
        self.assertEqual(response.status_code, 413)

    def test_old_telemetry_keeps_timestamp_and_rejects_future_or_invalid_dates(self):
        occurred = api._stamp(datetime.now(timezone.utc) - timedelta(days=365))
        body = {"event_id": str(uuid4()), "occurred_at": occurred,
                "kind": "render", "code": "render_failed", "route": "/monitoring/jobs/:id", "request_id": None}
        headers = self.headers() | {"Origin": "http://testserver"}
        with patch.object(api, "record_event", return_value="persisted") as record:
            response = self.client.post("/monitoring/api/telemetry", headers=headers, json=body)
            self.assertEqual(response.status_code, 202, response.text)
            self.assertEqual(record.call_args.args[0]["occurred_at"], occurred)
            for invalid in (api._stamp(datetime.now(timezone.utc) + timedelta(minutes=1)),
                            "2025-01-01T00:00:00", "bad-date"):
                with self.subTest(occurred_at=invalid):
                    response = self.client.post("/monitoring/api/telemetry", headers=headers,
                        json=body | {"occurred_at": invalid})
                    self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(record.call_count, 1)


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 24, 12, tzinfo=timezone.utc)
        self.monitor = {"heartbeat_at": self.now, "observed_at": self.now,
                        "activated_at": self.now - timedelta(days=3)}
        self.payload = {"last_successful_at": api._stamp(self.now - timedelta(seconds=5)),
                        "last_attempted_at": api._stamp(self.now), "completed_at": api._stamp(self.now), "errors": []}

    def coverage(self, payload, *, monitor=True, available=True):
        meta = api._meta(self.now, {})
        def query(conn, statement, *args, **kwargs):
            if "collector='canonical_collection'" in statement:
                if not available:
                    api._error(meta, "canonical_collection", "capability_unavailable")
                    return None
                return [{"observed_at": self.now, "payload": payload}] if payload is not None else []
            if "collector='monitor'" in statement:
                return [self.monitor] if monitor else []
            return []
        with patch.object(api, "_query", side_effect=query):
            api._coverage(None, meta, self.now)
        return meta

    def test_recent_canonical_success_and_monitor_are_both_required(self):
        meta = self.coverage(self.payload)
        self.assertEqual(meta["freshness"]["state"], "fresh")
        self.assertEqual(meta["freshness"]["observed_at"], self.payload["last_successful_at"])
        collection = meta["freshness"]["canonical_collection"]
        self.assertEqual(collection["observed_at"], api._stamp(self.now))
        for key in ("last_successful_at", "last_attempted_at", "completed_at", "errors"):
            self.assertEqual(collection[key], self.payload[key])
        self.assertEqual(self.coverage(self.payload, monitor=False)["freshness"]["state"], "unknown")
        self.monitor["heartbeat_at"] = self.now - timedelta(seconds=66)
        self.assertEqual(self.coverage(self.payload)["freshness"]["state"], "stale")

    def test_newer_observations_cannot_mask_stale_or_failed_canonical_collection(self):
        for seconds, errors, code in ((66, [], "collection_stale"),
                (5, [{"component": "canonical", "code": "collection_unavailable"}], "collection_failed"),
                (66, [{"component": "canonical", "code": "collection_unavailable"}], "collection_failed")):
            with self.subTest(seconds=seconds, errors=errors):
                payload = self.payload | {"last_successful_at": api._stamp(self.now - timedelta(seconds=seconds)), "errors": errors}
                meta = self.coverage(payload)
                self.assertEqual(meta["freshness"]["state"], "stale")
                self.assertIn({"component": "canonical_collection", "code": code,
                    "summary": "Monitoring evidence is unavailable for this component."}, meta["errors"])
        self.assertEqual(self.coverage(self.payload | {"last_successful_at": None,
            "errors": [{"code": "collection_unavailable"}]})["freshness"]["state"], "stale")

    def test_missing_or_malformed_collection_capability_is_unknown(self):
        for payload in (None, {}, [], self.payload | {"last_successful_at": "bad-date"},
                self.payload | {"last_successful_at": "2026-10-24T12:00:00"},
                self.payload | {"errors": None}):
            with self.subTest(payload=payload):
                self.assertEqual(self.coverage(payload)["freshness"]["state"], "unknown")
        meta = self.coverage(None, available=False)
        self.assertEqual(meta["freshness"]["state"], "unknown")
        self.assertIsNone(meta["freshness"]["observed_at"])
        self.assertTrue(any(e["code"] == "capability_unavailable" for e in meta["errors"]))

    def test_collection_lag_and_clock_boundaries(self):
        for seconds, expected in ((0, "fresh"), (65, "fresh"), (66, "stale"), (-1, "stale")):
            with self.subTest(age=seconds):
                self.assertEqual(self.coverage(self.payload | {
                    "last_successful_at": api._stamp(self.now - timedelta(seconds=seconds))})["freshness"]["state"], expected)
        for lag, expected in ((0, "fresh"), (65, "fresh"), (66, "stale"),
                (-1, "unknown"), (True, "unknown"), ("66", "unknown"), (float("inf"), "unknown"), (float("nan"), "unknown")):
            with self.subTest(lag=lag):
                meta = self.coverage(self.payload | {"lag_seconds": lag})
                self.assertEqual(meta["freshness"]["state"], expected)
                if expected == "unknown":
                    self.assertIsNone(meta["freshness"]["canonical_collection"]["lag_seconds"])

    def test_collection_errors_are_bounded_and_redacted(self):
        with patch.dict(os.environ, {"TEST_API_KEY": "private-value"}):
            meta = self.coverage(self.payload | {"errors": [{"component": "canonical", "code": "private-value" + "x" * 200,
                "detail": "private-value", "nested": {"private": "private-value"}}] * 60})
        errors = meta["freshness"]["canonical_collection"]["errors"]
        self.assertEqual(len(errors), 50)
        self.assertEqual(set(errors[0]), {"component", "code"})
        self.assertLessEqual(len(errors[0]["code"]), 128)
        self.assertNotIn("private-value", json.dumps(meta))


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "requires isolated smoke PostgreSQL")
class ReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "monitoring_api_" + uuid4().hex
        cls.dsn = os.environ["TEST_DATABASE_URL"]
        with psycopg.connect(cls.dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
        cls.env = patch.dict(os.environ, {"DATABASE_URL": make_conninfo(cls.dsn, options="-csearch_path=" + cls.schema)})
        cls.env.start()
        db.initialize()
        with db.connect() as conn:
            events.initialize_schema(conn)
            initialize_projection_schema(conn)

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        with psycopg.connect(cls.dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))

    def setUp(self):
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        self.conn.execute("BEGIN")
        self.addCleanup(self.conn.rollback)
        self.now = datetime.now(timezone.utc)
        self.source = str(uuid4())
        self.conn.execute("INSERT INTO newsletter_sources(id,title,url,enabled,discovery_failed) VALUES (%s,%s,%s,false,true)",
            (self.source, "Original source", "https://example.test/path?api_key=secret"))
        self.job = self.conn.execute("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,captured_at,raw_content,status)
            VALUES (%s,%s,'Original title','https://example.test/article?token=secret',%s,'RAW-SECRET','retired') RETURNING id""",
            (self.source, uuid4().hex, self.now)).fetchone()["id"]
        self.conn.execute("""INSERT INTO newsletter_monitoring_state(collector,heartbeat_at,activated_at,projection_version,observed_at,payload)
            VALUES ('monitor',%s,%s,1,%s,'{}')""", (self.now, self.now - timedelta(days=3), self.now))

    def read(self, resource, **kwargs):
        return api.read_monitoring(self.conn, resource, now=self.now, **kwargs)

    def insert_event(self, name, when, *, ingested=None, **kwargs):
        value = events.validate_event(event(name, when, **kwargs))
        self.conn.execute("INSERT INTO newsletter_monitoring_events(event_id,occurred_at,ingested_at,envelope) VALUES (%s,%s,%s,%s)",
            (name, when, ingested or self.now - timedelta(seconds=1), Jsonb(value)))

    def test_collection_freshness_uses_exact_collector_independent_of_history_cutoff(self):
        old = api._stamp(self.now - timedelta(hours=2))
        self.conn.execute("""INSERT INTO newsletter_monitoring_state(collector,observed_at,projection_version,payload)
            VALUES ('canonical_collection',%s,1,%s),('collection',%s,1,%s)""", (self.now,
            Jsonb({"last_successful_at": old, "last_attempted_at": api._stamp(self.now),
                   "completed_at": api._stamp(self.now), "errors": [{"code": "collection_unavailable"}]}),
            self.now, Jsonb({"last_successful_at": api._stamp(self.now), "errors": []})))
        with patch.dict(os.environ, {"MONITORING_HISTORY_FROM": api._stamp(self.now - timedelta(hours=1))}):
            meta = self.read("events")["meta"]
            self.assertEqual(meta["freshness"]["state"], "stale")
            self.assertEqual(meta["freshness"]["observed_at"], old)
            self.conn.execute("""UPDATE newsletter_monitoring_state SET payload=%s WHERE collector='canonical_collection'""",
                (Jsonb({"last_successful_at": api._stamp(self.now), "errors": [], "lag_seconds": 3600}),))
            self.assertEqual(self.read("events")["meta"]["freshness"]["state"], "stale")
            self.conn.execute("""UPDATE newsletter_monitoring_state SET payload=%s WHERE collector='canonical_collection'""",
                (Jsonb({"last_successful_at": api._stamp(self.now), "errors": [], "lag_seconds": 0}),))
            self.assertEqual(self.read("events")["meta"]["freshness"]["state"], "fresh")
            self.conn.execute("DELETE FROM newsletter_monitoring_state WHERE collector='canonical_collection'")
            self.assertEqual(self.read("events")["meta"]["freshness"]["state"], "unknown")

    def test_equal_timestamp_keyset_and_late_replay_watermark(self):
        for name in ("a", "b", "c"):
            self.insert_event(name, self.now - timedelta(seconds=10))
        first = self.read("events", limit=2)
        self.assertEqual([r["event_id"] for r in first["data"]["items"]], ["c", "b"])
        self.insert_event("aa", self.now - timedelta(seconds=10), ingested=self.now + timedelta(seconds=1))
        second = self.read("events", limit=2, cursor=first["data"]["next_cursor"])
        self.assertEqual([r["event_id"] for r in second["data"]["items"]], ["a"])
        self.assertIsNone(second["data"]["next_cursor"])
        self.assertEqual(first["meta"]["as_of"], second["meta"]["as_of"])

    def test_riyadh_exact_half_open_interval_does_not_remove_live_backlog(self):
        lower = self.now.replace(hour=21, minute=0, second=0, microsecond=0) - timedelta(days=1)
        upper = lower + timedelta(hours=1)
        self.insert_event("lower", lower)
        self.insert_event("upper", upper)
        self.insert_event("before", lower - timedelta(microseconds=1))
        filters = {"from": lower.astimezone(timezone(timedelta(hours=3))).isoformat(), "to": api._stamp(upper)}
        result = self.read("events", filters=filters)
        self.assertEqual([r["event_id"] for r in result["data"]["items"]], ["lower"])
        self.assertEqual(result["meta"]["range"]["from"], api._stamp(lower))
        self.assertEqual(len(self.read("jobs", filters=filters)["data"]["items"]), 1)
        self.assertEqual(result["meta"]["timezone"], "Asia/Riyadh")

    def test_bad_filters_cursor_and_request_limits(self):
        self.insert_event("a", self.now)
        self.insert_event("b", self.now)
        cursor = self.read("events", limit=1)["data"]["next_cursor"]
        cases = [{"filters": {"raw_payload": "yes"}}, {"filters": {"from": "2026-01-01T00:00:00"}},
                 {"filters": {"from": api._stamp(self.now), "to": api._stamp(self.now)}},
                 {"cursor": "not-json"}, {"cursor": cursor, "filters": {"component": "other"}},
                 {"limit": 101}, {"filters": {"component": "x'; DROP TABLE newsletter_jobs;--"}}]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(HTTPException) as error:
                self.read("events", **kwargs)
            self.assertEqual(error.exception.status_code, 422)
        value = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        for changes in ({"as_of": api._stamp(self.now + timedelta(seconds=31))},
                        {"as_of": "2025-01-01T00:00:00"}, {"resource": "incidents"},
                        {"v": True}, {"last": ["missing"]}):
            with self.subTest(changes=changes), self.assertRaises(HTTPException) as error:
                self.read("events", cursor=api._encode_cursor(value | changes))
            self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(self.conn.execute("SELECT count(*) AS n FROM newsletter_jobs").fetchone()["n"], 1)

    def test_old_cursor_retains_keyset_filters_and_ingestion_watermark(self):
        then = self.now - timedelta(days=365)
        filters = {"component": "generation"}
        for name in ("a", "b", "c"):
            self.insert_event(name, then - timedelta(seconds=10), ingested=then)
        first = api.read_monitoring(self.conn, "events", filters=filters, limit=2, now=then)
        self.assertEqual([r["event_id"] for r in first["data"]["items"]], ["c", "b"])
        self.insert_event("aa", then - timedelta(seconds=10), ingested=then + timedelta(seconds=1))
        second = self.read("events", filters=filters, limit=2, cursor=first["data"]["next_cursor"])
        self.assertEqual([r["event_id"] for r in second["data"]["items"]], ["a"])
        self.assertIsNone(second["data"]["next_cursor"])
        self.assertEqual(second["meta"]["as_of"], api._stamp(then))
        self.assertEqual(second["meta"]["current_state_as_of"], api._stamp(self.now))
        with self.assertRaises(HTTPException) as error:
            self.read("events", cursor=first["data"]["next_cursor"])
        self.assertEqual(error.exception.status_code, 422)

    def test_activation_history_preserves_recorded_gaps_and_expired_detail(self):
        activated = self.now - timedelta(days=400)
        occurred = self.now - timedelta(days=365)
        self.conn.execute("UPDATE newsletter_monitoring_state SET activated_at=%s WHERE collector='monitor'", (activated,))
        for code in ("detail_expired", "acknowledged_detail_evicted"):
            self.insert_event(code, occurred, kind="gap", code=code)
        self.conn.execute("""INSERT INTO newsletter_monitoring_incidents(incident_id,component,operation,scope_kind,scope_id,
            code,severity,lifecycle,last_occurred_at,recovered_at,detail_expired,projection_version,observed_at,payload)
            VALUES ('historic','generation','generate','global','test','generation_failed','error','recovered',%s,%s,true,1,%s,'{}')""",
            (occurred, occurred, self.now))
        self.conn.execute("""INSERT INTO newsletter_monitoring_alerts(alert_id,incident_id,state,queued_at,
            detail_expired,observed_at,projection_version,payload) VALUES ('historic-alert','historic','sent',%s,true,%s,1,'{}')""",
            (occurred, self.now))
        result = self.read("incidents", record_id="historic")
        coverage = result["meta"]["coverage"]
        self.assertEqual(coverage["activated_at"], api._stamp(activated))
        self.assertEqual(coverage["detail_from"], api._stamp(activated))
        self.assertEqual({gap["event_id"] for gap in coverage["gaps"]},
                         {"detail_expired", "acknowledged_detail_evicted"})
        self.assertTrue(result["data"]["detail_expired"])
        self.assertTrue(result["data"]["alerts"]["items"][0]["detail_expired"])
        self.assertEqual({row["code"] for row in self.read("events")["data"]["items"]},
                         {"detail_expired", "acknowledged_detail_evicted"})

    def test_read_only_real_schema_safe_sources_and_unknown_health(self):
        result = self.read("sources", record_id=self.source)
        self.assertTrue(result["data"]["paused"])
        self.assertIsNone(result["data"]["observed_at"])
        self.assertEqual(result["data"]["url"], "https://example.test/path")
        self.assertTrue(result["meta"]["partial"])
        self.assertEqual(result["meta"]["coverage"]["host_loss"], "unavailable")
        self.assertIn("worker", result["meta"]["coverage"]["missing_components"])
        self.assertNotIn("secret", json.dumps(result))
        self.conn.execute("""INSERT INTO newsletter_monitoring_health(health_id,component,task,vantage,status,observed_at,projection_version,payload)
            VALUES ('worker-test','worker','generation','local','success',%s,1,%s)""", (self.now - timedelta(seconds=66), Jsonb({"token": "HIDDEN"})))
        service = self.read("services")["data"]["items"][0]
        self.assertEqual(service["status"], "stale")
        self.assertEqual(service["recorded_status"], "success")
        self.assertNotIn("HIDDEN", json.dumps(service))

    def test_acknowledgement_image_completion_and_buffer_acceptance_not_verification(self):
        column = self.conn.execute("SELECT id FROM newsletter_columns LIMIT 1").fetchone()["id"]
        story = self.conn.execute("INSERT INTO newsletter_stories(job_id,column_id,headline,body) VALUES (%s,%s,'Headline','SECRET BODY') RETURNING id", (self.job, column)).fetchone()["id"]
        self.conn.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,status,ghost_id,delivered_at,image_completed)
            VALUES (%s,%s,'published','published','012345678901234567890123',%s,true)""", (story, uuid4(), self.now))
        self.conn.execute("""INSERT INTO newsletter_buffer_x_outbox(story_id,status,channel_id,ghost_post_id,payload,buffer_post_id,submitted_at)
            VALUES (%s,'submitted','channel','012345678901234567890123',%s,'buffer-1',%s)""", (story, Jsonb({"secret": "BUFFER PAYLOAD"}), self.now))
        result = self.read("jobs", record_id=str(self.job))
        item = result["data"]
        self.assertEqual(item["publication"]["intended_status"], "published")
        self.assertIsNotNone(item["publication"]["delivered_at"])
        self.assertTrue(item["publication"]["image_completed"])
        self.assertEqual(item["ghost_verification"], {"status": "unknown", "verified_at": None})
        self.assertEqual(item["image_verification"], {"status": "unknown", "verified_at": None})
        self.assertEqual(item["branches"]["buffer"]["items"][0]["status"], "submitted")
        self.assertIsNone(item["branches"]["buffer"]["items"][0]["sent_at"])
        self.assertTrue(item["branches"]["image_receipts"]["available"])
        self.assertNotIn("SECRET", json.dumps(result))
        self.assertNotIn("BUFFER PAYLOAD", json.dumps(result))

    def test_missing_capability_does_not_abort_other_reads(self):
        self.conn.execute("DROP TABLE newsletter_monitoring_health")
        result = self.read("jobs")
        self.assertEqual(len(result["data"]["items"]), 1)
        self.assertIn("services", [e["component"] for e in result["meta"]["errors"]])
        self.assertEqual(self.conn.execute("SELECT 1 AS n").fetchone()["n"], 1)

    def test_incident_detail_filters_alerts_and_payload_redaction(self):
        self.conn.execute("""INSERT INTO newsletter_monitoring_incidents(incident_id,component,operation,scope_kind,scope_id,
            code,severity,lifecycle,last_occurred_at,source_id,job_id,retry_state,projection_version,observed_at,payload)
            VALUES ('incident-1','generation','generate','job',%s,'generation_failed','error','active',%s,%s,%s,'held',1,%s,%s)""",
            (str(self.job), self.now, self.source, str(self.job), self.now, Jsonb({"password": "PRIVATE"})))
        self.conn.execute("""INSERT INTO newsletter_monitoring_alerts(alert_id,incident_id,transition,state,queued_at,
            observed_at,projection_version,payload) VALUES ('alert-1','incident-1','qualified','uncertain',%s,%s,1,%s)""",
            (self.now, self.now, Jsonb({"bot_token": "PRIVATE"})))
        result = self.read("incidents", filters={"source_id": self.source, "job_id": str(self.job), "lifecycle": "active", "retry_state": "held"})
        self.assertEqual([r["incident_id"] for r in result["data"]["items"]], ["incident-1"])
        detail = self.read("incidents", record_id="incident-1")
        self.assertEqual(detail["data"]["alerts"]["items"][0]["state"], "uncertain")
        self.assertNotIn("PRIVATE", json.dumps(detail))

    def test_signed_http_reads_and_read_only_transaction(self):
        AuthTests.setUpClass()
        auth = AuthTests()
        auth.setUp()
        self.addCleanup(auth.doCleanups)
        for resource in ("overview", "jobs", "sources", "events", "incidents", "services"):
            with self.subTest(resource=resource):
                response = auth.client.get("/monitoring/api/" + resource, headers=auth.headers())
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(set(response.json()), {"data", "meta"})
                self.assertEqual(response.headers["cache-control"], "private, no-store")
        def attempted_write(conn, *args, **kwargs):
            conn.execute("INSERT INTO newsletter_columns(name) VALUES ('forbidden-monitor-write')")
        with patch.object(api, "read_monitoring", side_effect=attempted_write):
            response = auth.client.get("/monitoring/api/jobs", headers=auth.headers())
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.conn.execute("SELECT count(*) AS n FROM newsletter_columns WHERE name='forbidden-monitor-write'").fetchone()["n"], 0)

    def test_stored_event_redaction_and_invalid_envelope_never_return_raw(self):
        self.insert_event("redacted", self.now, summary="Request failed: https://private.test?token=do-not-leak")
        self.conn.execute("INSERT INTO newsletter_monitoring_events(event_id,occurred_at,ingested_at,envelope) VALUES ('invalid',%s,%s,%s)",
            (self.now, self.now, Jsonb({"raw_response": "PRIVATE MODEL BODY"})))
        result = self.read("events")
        text = json.dumps(result)
        self.assertNotIn("PRIVATE MODEL BODY", text)
        self.assertNotIn("private.test", text)
        self.assertIn("invalid_stored_event", text)
        self.assertIn("[redacted]", text)

    def test_attention_uses_canonical_exhaustion_even_without_monitor_incident(self):
        overview = self.read("overview")
        item = overview["data"]["attention"]["jobs"]["items"][0]
        self.assertEqual(item["id"], str(self.job))
        self.assertEqual(item["reason"], "processing_exhausted")
        self.conn.execute("UPDATE newsletter_jobs SET status='failed',attempts=2 WHERE id=%s", (self.job,))
        result = self.read("jobs", filters={"retry_state": "exhausted"})
        self.assertEqual(result["data"]["items"][0]["retry_state"], "exhausted")
        for status in ("failed", "pending"):
            self.conn.execute("UPDATE newsletter_jobs SET status=%s WHERE id=%s", (status, self.job))
            self.assertEqual(self.read("overview")["data"]["attention"]["jobs"]["items"][0]["reason"], "processing_exhausted")

    def test_history_baseline_uses_exact_incident_producing_occurrences(self):
        from urllib.parse import parse_qsl, urlsplit
        cutoff = self.now - timedelta(hours=1)
        old = cutoff - timedelta(days=1)
        # All episodes began before the baseline; only exact new failure/attention/
        # uncertain members qualify, even if success advances last_occurred_at.
        fixtures = (("old", "active", "failure", old),
                    ("repeat", "active", "failure", cutoff),
                    ("success-only", "active", "success", self.now),
                    ("late", "active", "failure", old),
                    ("attention", "active", "attention", cutoff),
                    ("uncertain", "active", "uncertain", cutoff),
                    ("recovered-old", "recovered", "success", self.now),
                    ("recovered-new", "recovered", "failure", cutoff))
        for identity, lifecycle, outcome, occurred in fixtures:
            self.conn.execute("""INSERT INTO newsletter_monitoring_incidents(incident_id,component,operation,scope_kind,scope_id,
                code,severity,lifecycle,first_occurred_at,last_occurred_at,recovered_at,source_id,projection_version,observed_at,payload)
                VALUES (%s,'generation','generate','source',%s,'generation_failed','error',%s,%s,%s,%s,%s,1,%s,'{}')""",
                (identity, self.source, lifecycle, old, self.now, self.now if lifecycle == "recovered" else None, self.source, self.now))
            for suffix, when, result in (("-old", old, "failure"), ("-latest", occurred, outcome)):
                name = identity + suffix
                self.insert_event(name, when, outcome=result, references={"source_id": self.source})
                self.conn.execute("INSERT INTO newsletter_monitoring_incident_events(incident_id,event_id) VALUES (%s,%s)", (identity, name))
        # Same scope/code without exact membership must not resurrect the old episode.
        self.insert_event("unrelated", self.now, references={"source_id": self.source})
        with patch.dict(os.environ, {"MONITORING_HISTORY_FROM": api._stamp(cutoff)}):
            expected = {"repeat", "attention", "uncertain", "recovered-new"}
            self.assertEqual({i["incident_id"] for i in self.read("incidents")["data"]["items"]}, expected)
            overview = self.read("overview")["data"]
            self.assertEqual({i["incident_id"] for i in overview["attention"]["items"]}, expected - {"recovered-new"})
            for sources in (overview["source_health"]["items"], self.read("sources")["data"]["items"],
                            [self.read("sources", record_id=self.source)["data"]]):
                self.assertEqual({i["incident_id"] for i in sources[0]["current_incidents"]["items"]}, expected - {"recovered-new"})
            counts = {c["name"]: c for c in overview["counts"]}
            self.assertEqual(counts["active_incidents"]["value"], 3)
            self.assertEqual(counts["recovered_incidents"]["value"], 1)
            for name in ("active_incidents", "recovered_incidents", "failure_occurrences"):
                link = urlsplit(counts[name]["href"])
                subset = dict(parse_qsl(link.query))
                self.assertEqual(subset["from"], api._stamp(cutoff))
                self.assertEqual(len(self.read(link.path.rsplit("/", 1)[1], filters=subset)["data"]["items"]), counts[name]["value"])
            historic = {"from": api._stamp(old)}
            self.assertEqual(len(self.read("incidents", filters=historic)["data"]["items"]), len(fixtures))
            self.assertEqual(len(self.read("overview", filters=historic)["data"]["attention"]["items"]), 6)
            detail = self.read("incidents", record_id="success-only")["data"]
            self.assertEqual({e["event_id"] for e in detail["events"]["items"]}, {"success-only-old", "success-only-latest"})
            self.assertEqual(self.read("events", record_id="late-latest")["data"]["occurred_at"], api._stamp(old))
            self.assertNotIn("late-latest", {e["event_id"] for e in self.read("events")["data"]["items"]})
            self.assertIn("late-latest", {e["event_id"] for e in self.read("events", filters=historic)["data"]["items"]})
            for i in range(51):
                name = f"timeline-{i:03}"
                self.insert_event(name, old)
                self.conn.execute("INSERT INTO newsletter_monitoring_incident_events(incident_id,event_id) VALUES ('success-only',%s)", (name,))
            timeline = self.read("incidents", record_id="success-only")["data"]["events"]
            subset = dict(parse_qsl(urlsplit(timeline["href"]).query))
            second = self.read("events", filters=subset, cursor=timeline["next_cursor"])["data"]
            self.assertEqual(len(timeline["items"]) + len(second["items"]), 53)
            self.assertIsNone(second["next_cursor"])
        self.assertEqual(len(self.read("incidents")["data"]["items"]), len(fixtures))

    def test_history_baseline_hides_old_terminal_jobs_but_keeps_current_attention(self):
        cutoff = self.now - timedelta(hours=1)
        self.conn.execute("INSERT INTO newsletter_events(job_id,event,attempt,created_at) VALUES (%s,'generation_retired',2,%s)",
            (self.job, cutoff - timedelta(days=1)))
        with patch.dict(os.environ, {"MONITORING_HISTORY_FROM": api._stamp(cutoff)}):
            def attention(**kwargs):
                return self.read("overview", **kwargs)["data"]["attention"]["jobs"]["items"]
            self.assertEqual(attention(), [])
            self.assertEqual(len(attention(filters={"from": api._stamp(cutoff - timedelta(days=2))})), 1)
            detail = self.read("jobs", record_id=str(self.job))["data"]
            self.assertEqual(detail["canonical_timeline"]["items"][0]["event"], "generation_retired")
            self.conn.execute("INSERT INTO newsletter_events(job_id,event,attempt,created_at) VALUES (%s,'generation_failed',2,%s)", (self.job, cutoff))
            self.assertEqual(attention()[0]["reason"], "processing_exhausted")
            self.conn.execute("DELETE FROM newsletter_events WHERE job_id=%s AND created_at >= %s", (self.job, cutoff))
            self.conn.execute("UPDATE newsletter_jobs SET status='failed',attempts=2 WHERE id=%s", (self.job,))
            self.assertEqual(attention(), [])
            self.assertEqual(next(c for c in self.read("overview")["data"]["counts"] if c["name"] == "backlog")["value"], 1)
            column = self.conn.execute("SELECT id FROM newsletter_columns LIMIT 1").fetchone()["id"]
            story = self.conn.execute("INSERT INTO newsletter_stories(job_id,column_id,headline,body) VALUES (%s,%s,'Headline','PRIVATE') RETURNING id", (self.job, column)).fetchone()["id"]
            ghost_id = "012345678901234567890123"
            self.conn.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,status,ghost_id,delivered_at,mutation_pending)
                VALUES (%s,%s,'draft','published',%s,%s,true)""", (story, uuid4(), ghost_id, self.now))
            self.assertEqual(attention(), [])
            self.assertTrue(self.conn.execute("SELECT mutation_pending FROM newsletter_publications WHERE story_id=%s", (story,)).fetchone()["mutation_pending"])
            self.conn.execute("INSERT INTO newsletter_events(job_id,event,attempt,created_at) VALUES (%s,'generation_failed',2,%s)", (self.job, cutoff))
            self.assertEqual(attention()[0]["reason"], "ghost_write_uncertain")
            self.conn.execute("DELETE FROM newsletter_events WHERE job_id=%s AND created_at >= %s", (self.job, cutoff))
            self.conn.execute("UPDATE newsletter_publications SET mutation_pending=false,assessment_hold_id=1 WHERE story_id=%s", (story,))
            self.conn.execute("UPDATE newsletter_jobs SET status='complete' WHERE id=%s", (self.job,))
            self.assertEqual(attention(), [])
            self.conn.execute("INSERT INTO newsletter_events(job_id,event,attempt,created_at) VALUES (%s,'generation_failed',2,%s)", (self.job, cutoff))
            self.assertEqual(attention()[0]["reason"], "assessment_hold")
            self.conn.execute("DELETE FROM newsletter_events WHERE job_id=%s AND created_at >= %s", (self.job, cutoff))
            self.assertEqual(attention(), [])
            self.conn.execute("UPDATE newsletter_publications SET assessment_hold_id=NULL WHERE story_id=%s", (story,))
            self.conn.execute("""INSERT INTO newsletter_monitoring_state(collector,observed_at,projection_version,payload)
                VALUES (%s,%s,1,%s)""", ("verification:job:" + str(self.job), self.now,
                Jsonb({"ghost_verification": {"status": "draft", "ghost_id": ghost_id, "verified_at": api._stamp(self.now)}})))
            self.assertEqual(attention(), [])
            self.conn.execute("INSERT INTO newsletter_events(job_id,event,attempt,created_at) VALUES (%s,'generation_completed',2,%s)", (self.job, cutoff))
            self.assertEqual(attention()[0]["reason"], "reviewable_managed_draft")

    def test_generation_requires_model_evidence_not_processing(self):
        self.conn.execute("UPDATE newsletter_jobs SET status='processing',attempts=1,lease_until=%s WHERE id=%s", (self.now + timedelta(minutes=1), self.job))
        def state():
            return next(s["state"] for s in self.read("jobs", record_id=str(self.job))["data"]["stages"] if s["stage"] == "generation")
        self.assertEqual(state(), "unknown")
        self.conn.execute("INSERT INTO newsletter_events(job_id,event,attempt) VALUES (%s,'generation_started',1)", (self.job,))
        self.assertEqual(state(), "unknown")
        self.conn.execute("INSERT INTO newsletter_events(job_id,event,attempt) VALUES (%s,'llm_started',1)", (self.job,))
        self.assertEqual(state(), "running")
        self.conn.execute("UPDATE newsletter_jobs SET attempts=2 WHERE id=%s", (self.job,))
        self.assertEqual(state(), "unknown")
        self.conn.execute("INSERT INTO newsletter_events(job_id,event,attempt) VALUES (%s,'generation_failed',1)", (self.job,))
        self.assertEqual(state(), "failed")

    def test_managed_draft_attention_requires_fresh_identity_bound_verification(self):
        self.conn.execute("UPDATE newsletter_jobs SET status='complete' WHERE id=%s", (self.job,))
        column = self.conn.execute("SELECT id FROM newsletter_columns LIMIT 1").fetchone()["id"]
        story = self.conn.execute("INSERT INTO newsletter_stories(job_id,column_id,headline,body) VALUES (%s,%s,'Headline','PRIVATE') RETURNING id", (self.job, column)).fetchone()["id"]
        ghost_id = "012345678901234567890123"
        self.conn.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,status,ghost_id,delivered_at)
            VALUES (%s,%s,'draft','published',%s,%s)""", (story, uuid4(), ghost_id, self.now))
        def attention():
            return self.read("overview")["data"]["attention"]["jobs"]["items"]
        self.assertEqual(attention(), [])  # Intent and delivery never establish current state.
        self.conn.execute("""INSERT INTO newsletter_monitoring_state(collector,observed_at,projection_version,payload)
            VALUES (%s,%s,1,'{}')""", ("verification:job:" + str(self.job), self.now))
        verified = {"status": "draft", "ghost_id": ghost_id, "verified_at": api._stamp(self.now)}
        for changes, expected in (({}, True), ({"verified_at": api._stamp(self.now - timedelta(seconds=65))}, True),
                ({"verified_at": api._stamp(self.now - timedelta(seconds=66))}, False),
                ({"verified_at": api._stamp(self.now + timedelta(seconds=1))}, False),
                ({"verified_at": "bad-date"}, False), ({"verified_at": "2026-01-01T00:00:00"}, False),
                ({"read_status": "unavailable"}, False), ({"ghost_id": "different"}, False),
                ({"ghost_id": None}, False), ({"status": "published"}, False),
                ({"status": "scheduled"}, False), ({"status": "absent"}, False), ({"status": "unknown"}, False)):
            with self.subTest(changes=changes):
                self.conn.execute("UPDATE newsletter_monitoring_state SET payload=%s WHERE collector=%s",
                    (Jsonb({"ghost_verification": verified | changes}), "verification:job:" + str(self.job)))
                items = attention()
                self.assertEqual(bool(items), expected)
                if expected:
                    self.assertEqual(items[0]["reason"], "reviewable_managed_draft")
                    self.assertEqual(items[0]["story_id"], str(story))
                    self.assertEqual(items[0]["ghost_verification"]["freshness"], "fresh")
                    self.assertEqual(items[0]["href"], "/monitoring/jobs/" + str(self.job))
                    self.assertEqual(items[0]["ghost_href"], "/ghost/#/editor/post/" + ghost_id)
                    self.assertEqual(items[0]["source_url"], "https://example.test/article")
                    self.assertIn("Ghost read", items[0]["why"])
        self.conn.execute("UPDATE newsletter_monitoring_state SET payload=%s WHERE collector=%s",
            (Jsonb({"ghost_verification": verified}), "verification:job:" + str(self.job)))
        self.conn.execute("UPDATE newsletter_publications SET mutation_pending=true WHERE story_id=%s", (story,))
        self.assertEqual(attention()[0]["reason"], "ghost_write_uncertain")

    def test_source_counts_and_incident_duration_use_separate_saved_clocks(self):
        lower = self.now - timedelta(hours=1)
        self.conn.execute("UPDATE newsletter_jobs SET discovered_at=%s,article_captured_at=%s WHERE id=%s",
            (lower - timedelta(microseconds=1), lower, self.job))
        self.conn.execute("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,raw_content,status,discovered_at,article_captured_at)
            VALUES (%s,%s,'title','https://example.test','PRIVATE','failed',%s,%s)""", (self.source, uuid4().hex, lower, self.now))
        for identity, job, first, lifecycle in (("source-outage", None, lower, "active"),
                ("article-extraction", str(self.job), lower + timedelta(minutes=10), "active"),
                ("old-recovered", None, lower, "recovered")):
            self.conn.execute("""INSERT INTO newsletter_monitoring_incidents(incident_id,component,operation,scope_kind,scope_id,
                code,severity,lifecycle,first_occurred_at,last_occurred_at,source_id,job_id,projection_version,observed_at,payload)
                VALUES (%s,'capture','extract','source',%s,'capture_failed','error',%s,%s,%s,%s,%s,1,%s,'{}')""",
                (identity, self.source, lifecycle, first, self.now, self.source, job, self.now))
        filters = {"from": api._stamp(lower), "to": api._stamp(self.now)}
        source = self.read("sources", record_id=self.source, filters=filters)["data"]
        self.assertTrue(source["paused"])
        self.assertEqual(source["recent_counts"]["discovered"], 1)
        self.assertEqual(source["recent_counts"]["captured"], 1)
        self.assertEqual(source["recent_counts"]["range"], filters)
        from urllib.parse import parse_qsl, urlsplit
        for name in ("discovered", "captured"):
            subset = dict(parse_qsl(urlsplit(source["recent_counts"][name + "_href"]).query))
            self.assertEqual(len(self.read("jobs", filters=subset)["data"]["items"]), source["recent_counts"][name])
        incidents = {i["incident_id"]: i for i in source["current_incidents"]["items"]}
        self.assertEqual(set(incidents), {"source-outage", "article-extraction"})
        self.assertEqual(incidents["source-outage"]["duration_seconds"], 3600)
        self.assertEqual(incidents["source-outage"]["impact_scope"], "source")
        self.assertEqual(incidents["article-extraction"]["duration_seconds"], 3000)
        self.assertEqual(incidents["article-extraction"]["impact_scope"], "article")
        self.assertIsNone(source["seconds_since_last_success"])
        self.conn.execute("UPDATE newsletter_sources SET last_discovery=%s WHERE id=%s", (lower, self.source))
        self.assertEqual(self.read("sources", record_id=self.source)["data"]["seconds_since_last_success"], 3600)
        self.conn.execute("DROP TABLE newsletter_monitoring_incidents CASCADE")
        source = self.read("sources", record_id=self.source)["data"]
        self.assertFalse(source["current_incidents"]["available"])
        self.assertTrue(source["recent_counts"]["available"])

    def test_generation_and_native_correlations_expose_only_saved_pg_evidence(self):
        self.conn.execute("""INSERT INTO newsletter_fast_track(bot_id,telegram_user_id,telegram_chat_id,message_id,original_url,normalized_url,job_id)
            VALUES (123,456,-789,826,'https://example.test','https://example.test',%s)""", (self.job,))
        with patch("httpx.get", side_effect=AssertionError("GET must read PostgreSQL only")):
            detail = self.read("jobs", record_id=str(self.job))["data"]
        generation = detail["generation_evidence"]
        self.assertIsNone(generation["model"])
        self.assertIsNone(generation["prompt_version"])
        self.assertIsNotNone(generation["snapshot"]["snapshot_id"])
        self.assertIsNone(generation["snapshot"]["story_id"])
        submission = detail["branches"]["source_submissions"]["items"][0]
        self.assertEqual((submission["bot_id"], submission["telegram_chat_id"], submission["message_id"]), ("123", "-789", "826"))
        self.assertFalse(detail["branches"]["native_intake"]["available"])
        self.assertNotIn("RAW-SECRET", json.dumps(detail))
        self.assertNotIn("raw_content", json.dumps(detail))

    def test_count_links_match_saved_activity_and_recovery_clock(self):
        from urllib.parse import parse_qsl, urlsplit
        lower = self.now - timedelta(hours=1)
        filters = {"from": api._stamp(lower), "to": api._stamp(self.now)}
        for stamp in (lower, lower + timedelta(minutes=1), self.now):
            self.conn.execute("INSERT INTO newsletter_events(job_id,event,attempt,created_at) VALUES (%s,'capture_saved',1,%s)", (self.job, stamp))
        column = self.conn.execute("SELECT id FROM newsletter_columns LIMIT 1").fetchone()["id"]
        story = self.conn.execute("INSERT INTO newsletter_stories(job_id,column_id,headline,body,created_at) VALUES (%s,%s,'Headline','PRIVATE',%s) RETURNING id", (self.job, column, lower)).fetchone()["id"]
        self.conn.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,status,ghost_id,delivered_at)
            VALUES (%s,%s,'draft','published','012345678901234567890123',%s)""", (story, uuid4(), lower))
        self.insert_event("later-failure", self.now)
        self.insert_event("in-range-failure", lower)
        self.insert_event("in-range-success", lower, outcome="success", severity="info")
        for identity, lifecycle, last, recovery in (("active", "active", lower - timedelta(hours=2), None),
                ("recovered-inside", "recovered", lower - timedelta(hours=2), lower),
                ("recovered-at-upper", "recovered", lower, self.now)):
            self.conn.execute("""INSERT INTO newsletter_monitoring_incidents(incident_id,component,operation,scope_kind,scope_id,
                code,severity,lifecycle,last_occurred_at,recovered_at,projection_version,observed_at,payload)
                VALUES (%s,'capture','extract','source',%s,'capture_failed','error',%s,%s,%s,1,%s,'{}')""",
                (identity, self.source, lifecycle, last, recovery, self.now))
        result = self.read("overview", filters=filters)["data"]
        counts = {c["name"]: c for c in result["counts"]}
        self.assertEqual(counts["captured_articles"]["value"], 1)  # Repeated saved capture events count once.
        self.assertEqual(counts["failure_occurrences"]["value"], 1)
        self.assertEqual(counts["recovered_incidents"]["value"], 1)
        self.assertEqual(counts["active_incidents"]["value"], 1)  # Current state ignores history interval.
        for count in counts.values():
            with self.subTest(name=count["name"]):
                link = urlsplit(count["href"])
                subset = dict(parse_qsl(link.query))
                rows = self.read(link.path.rsplit("/", 1)[1], filters=subset)["data"]["items"]
                self.assertEqual(len(rows), count["value"])
        self.assertEqual(self.read("events", filters=filters | {"outcome": "success"})["data"]["items"][0]["event_id"], "in-range-success")
        self.assertEqual(self.read("overview", filters=filters | {"outcome": "success"})["data"]["recent_changes"]["items"][0]["event_id"], "in-range-success")

    def test_overview_links_and_cursors_retain_filters_and_live_only(self):
        from urllib.parse import parse_qsl, urlsplit
        for i in range(52):
            self.conn.execute("INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,raw_content,status) VALUES (%s,%s,'title','https://example.test','text','pending')", (self.source, str(i)))
        section = self.read("overview", filters={"source_id": self.source})["data"]["live_jobs"]
        filters = dict(parse_qsl(urlsplit(section["href"]).query))
        self.assertEqual(filters, {"source_id": self.source, "live_only": "true"})
        second = self.read("jobs", filters=filters, cursor=section["next_cursor"])
        self.assertEqual(len(second["data"]["items"]), 2)
        self.assertNotIn(str(self.job), [r["id"] for r in second["data"]["items"]])
        with self.assertRaises(HTTPException):
            self.read("jobs", filters={"source_id": self.source}, cursor=section["next_cursor"])
        with patch.dict(os.environ, {"MONITORING_HISTORY_FROM": api._stamp(self.now - timedelta(hours=1))}):
            section = self.read("overview", filters={"source_id": self.source})["data"]["live_jobs"]
            filters = dict(parse_qsl(urlsplit(section["href"]).query))
            second = self.read("jobs", filters=filters, cursor=section["next_cursor"])
            self.assertEqual(len(second["data"]["items"]), 2)

    def test_canonical_and_alert_history_beyond_fifty(self):
        for i in range(53):
            self.conn.execute("INSERT INTO newsletter_events(job_id,event,attempt) VALUES (%s,'llm_started',1)", (self.job,))
            self.conn.execute("INSERT INTO newsletter_monitoring_alerts(alert_id,incident_id,state,queued_at,observed_at,projection_version,payload) VALUES (%s,'episode','failed',%s,%s,1,'{}')", (f"alert-{i:03}", self.now, self.now))
            self.insert_event(f"attempt-{i:03}", self.now, component="alert_transport", operation_id="alert-000")
        for resource, filters in (("canonical-events", {"job_id": str(self.job)}), ("alerts", {"incident_id": "episode"}), ("events", {"alert_id": "alert-000"})):
            first = self.read(resource, filters=filters)["data"]
            self.assertEqual(len(first["items"]), 50)
            second = self.read(resource, filters=filters, cursor=first["next_cursor"])["data"]
            self.assertEqual(len(second["items"]), 3)
            self.assertIsNone(second["next_cursor"])
        detail = self.read("jobs", record_id=str(self.job))["data"]
        self.assertIsNotNone(detail["canonical_timeline"]["next_cursor"])
        self.assertTrue(detail["branches"]["legacy_assessments"].get("available", True))
        self.assertTrue(detail["branches"]["source_submissions"].get("available", True))
        self.assertEqual(self.read("weekly")["data"]["items"], [])

    def test_incident_events_require_exact_membership(self):
        for name in ("member", "other-member", "shared", "unrelated-same-code"):
            self.insert_event(name, self.now)
        self.assertEqual(self.read("events", filters={"incident_id": "episode"})["data"]["items"], [])
        self.conn.execute("DROP TABLE newsletter_monitoring_incident_events")
        missing = self.read("events", filters={"incident_id": "episode"})
        self.assertFalse(missing["data"]["available"])
        initialize_projection_schema(self.conn)
        self.conn.execute("""INSERT INTO newsletter_monitoring_incident_events(incident_id,event_id) VALUES
            ('episode','member'),('episode','shared'),('other-episode','other-member'),('other-episode','shared')""")
        for episode, expected in (("episode", ["shared", "member"]),
                                  ("other-episode", ["shared", "other-member"]), ("unknown-episode", [])):
            with self.subTest(episode=episode):
                result = self.read("events", filters={"incident_id": episode})
                self.assertEqual([r["event_id"] for r in result["data"]["items"]], expected)

    def test_assessment_and_submission_history_pages_and_weekly_evidence(self):
        for i in range(53):
            assessment = self.conn.execute("""INSERT INTO newsletter_source_assessments(job_id,request_id,automatic,policy,model,source,preferences,preference_version,preference_input_version,capture_hash,input_hash)
                VALUES (%s,%s,false,'source-editorial-v1','jev-1.13.0','{}','{}','v1','v1',%s,%s) RETURNING id""",
                (self.job, uuid4(), "a" * 64, "b" * 64)).fetchone()["id"]
            self.conn.execute("INSERT INTO newsletter_source_assessment_attempts(assessment_id,attempt,claimed_at,outcome,diagnostics) VALUES (%s,1,%s,'failed','{}')", (assessment, self.now))
            self.conn.execute("""INSERT INTO newsletter_fast_track(bot_id,telegram_user_id,telegram_chat_id,message_id,original_url,normalized_url,job_id)
                VALUES (1,1,-1,%s,'https://example.test','https://example.test',%s)""", (i + 1, self.job))
        for resource in ("assessments", "assessment-attempts", "source-submissions"):
            first = self.read(resource, filters={"job_id": str(self.job)})["data"]
            self.assertEqual(len(first["items"]), 50)
            second = self.read(resource, filters={"job_id": str(self.job)}, cursor=first["next_cursor"])["data"]
            self.assertEqual(len(second["items"]), 3)
            self.assertIsNone(second["next_cursor"])
        self.conn.execute("INSERT INTO newsletter_digests(week_start,integration_id,status,html) VALUES ('2026-10-18',%s,'failed','PRIVATE WEEKLY BODY')", (uuid4(),))
        weekly = self.read("weekly")["data"]["items"]
        self.assertEqual(weekly[0]["status"], "failed")
        self.assertNotIn("PRIVATE", json.dumps(weekly))
        column = self.conn.execute("SELECT id FROM newsletter_columns LIMIT 1").fetchone()["id"]
        story = self.conn.execute("INSERT INTO newsletter_stories(job_id,column_id,headline,body) VALUES (%s,%s,'Headline','PRIVATE') RETURNING id", (self.job, column)).fetchone()["id"]
        self.conn.execute("""INSERT INTO newsletter_assessments(story_id,story_revision,model,rubric_version,source,brief,context,input_hash,status)
            VALUES (%s,1,'jev-1.13.0','draftability-v1','{}','{}','{}',%s,'failed')""", (story, "a" * 64))
        legacy = self.read("jobs", record_id=str(self.job))["data"]["branches"]["legacy_assessments"]["items"]
        self.assertEqual(legacy[0]["status"], "failed")
        self.assertNotIn("brief", legacy[0])

    def test_overview_counts_are_not_bounded_page_lengths(self):
        for i in range(103):
            self.insert_event("failure-" + str(i), self.now - timedelta(seconds=1))
        self.conn.execute("UPDATE newsletter_jobs SET status='pending' WHERE id=%s", (self.job,))
        result = self.read("overview")
        counts = {value["name"]: value for value in result["data"]["counts"]}
        self.assertEqual(counts["failure_occurrences"]["value"], 103)
        self.assertEqual(counts["failure_occurrences"]["unit"], "occurrence")
        self.assertEqual(counts["backlog"]["value"], 1)
        self.assertEqual(counts["backlog"]["basis"], "current")
        self.assertEqual(len(result["data"]["recent_changes"]["items"]), 50)
        self.assertIsNotNone(result["data"]["recent_changes"]["next_cursor"])


if __name__ == "__main__":
    unittest.main()
