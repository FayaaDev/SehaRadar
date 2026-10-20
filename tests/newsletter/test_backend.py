"""Run: PYTHONPATH=backend TEST_DATABASE_URL=postgresql://... python -m unittest discover -s tests/newsletter -v.

Tests use a disposable PostgreSQL schema, real SQL and controlled HTTP responses.
No paid provider or live ChangeDetection credentials are required.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient
from psycopg import sql

from newsletter.app import app
from newsletter.db import DEFAULT_COLUMNS, connect, initialize, record_event
from newsletter.digest import local_today
from newsletter.services import ServiceError, generate_story, llm_configured, public_url, sync_sources
from newsletter.worker import process_one


WATCH = "12345678-1234-4234-8234-123456789abc"
REAL_CLIENT = httpx.Client


class ValidationTests(unittest.TestCase):
    def test_retired_story_mutations_authenticate_without_payload_validation_or_database(self):
        with patch.dict(os.environ, {"APP_TOKEN": "retirement-test"}), patch("newsletter.app.initialize"), patch(
                "newsletter.app.connect", side_effect=AssertionError("Retired route touched database")), TestClient(app) as api:
            for mode in ("false", "true"):
                with patch.dict(os.environ, {"APP_TOKEN": "retirement-test", "EPINEWS_GHOST_ONLY": mode}):
                    for method, suffix in (("PATCH", ""), ("POST", "/approve"), ("POST", "/reject")):
                        for body in (None, b"{}", b"[]", b"true", b'{"mode":"later","column_id":-1}', b"{invalid-json"):
                            path = "/api/stories/99999999" + suffix
                            for token, status in ((None, 401), ("wrong", 401), ("retirement-test", 410)):
                                with self.subTest(mode=mode, method=method, suffix=suffix, body=body, token=token):
                                    headers = {"Content-Type": "application/json"}
                                    if token:
                                        headers["Authorization"] = "Bearer " + token
                                    response = api.request(method, path, content=body, headers=headers)
                                    self.assertEqual(response.status_code, status, response.text)
                                    if status == 401:
                                        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
                                    else:
                                        self.assertIn("Ghost", response.json()["detail"])

    def test_event_fields_reject_untrusted_text_and_invalid_types(self):
        from unittest.mock import Mock
        db = Mock()
        for fields in ({"event": "provider-secret"}, {"event": "generation_failed", "detail": "provider-secret"},
                       {"event": "generation_started", "attempt": True},
                       {"event": "publication_started", "revision": -1}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                record_event(db, 1, **fields)
        db.execute.assert_not_called()

    def test_public_urls(self):
        for value in ("file:///tmp/a", "http://127.0.0.1/", "http://[::1]/",
                      "http://169.254.169.254/", "http://10.0.0.2/",
                      "http://224.0.0.1/", "http://[ff02::1]/",
                      "https://user:secret@example.com/", "http://localhost/",
                      "http://[::ffff:127.0.0.1]/", "https://example.com\n/a"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                public_url(value)
        public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        with patch("newsletter.services.socket.getaddrinfo", return_value=public):
            self.assertEqual(public_url("https://example.com/news"), "https://example.com/news")
        with patch("newsletter.services.socket.getaddrinfo", return_value=public + [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 443))]):
            with self.assertRaises(ValueError):
                public_url("https://example.com/")

    def test_llm_environment(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(llm_configured())
            for key, value in (("LLM_BASE_URL", "https://model.test/v1"),
                               ("LLM_API_KEY", "secret"), ("LLM_MODEL", "test")):
                os.environ[key] = value
            self.assertTrue(llm_configured())
            for key in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
                with patch.dict(os.environ, {key: " "}):
                    self.assertFalse(llm_configured())


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required for PostgreSQL integration")
class BackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "newsletter_test_" + uuid4().hex
        cls.env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"],
            "PGOPTIONS": f"-c search_path={cls.schema}",
            "CHANGEDETECTION_URL": "http://cd.test/",
            "CHANGEDETECTION_API_KEY": "cd-secret",
            "LLM_BASE_URL": "http://model.test/v1/",
            "LLM_API_KEY": "llm-secret",
            "LLM_MODEL": "fixture-model",
            "APP_TOKEN": "",
            "EPINEWS_REQUIRE_AUTH": "false",
            "GHOST_PUBLISHING_ENABLED": "false",
            "GHOST_ADMIN_API_KEY": "",
            "TYPESAFE_ENABLED": "false",
            "NEWSLETTER_WEEKDAY": "",
            # Legacy cadence for existing suites; dedicated tests cover the defaults.
            "DISCOVERY_INTERVAL_HOURS": "0", "DISCOVERY_NEW_ONLY": "false", "EPINEWS_REQUIRE_APPROVAL": "false",
            "RELEVANCE_FILTER_URL": "https://classifier.test", "EMBEDDING_MODEL": "", "SOCIAL_WEBHOOK_URLS": "", "IMAGE_OUTPUT_FORMAT": "",
        })
        cls.env.start()
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
        initialize()

    @classmethod
    def tearDownClass(cls):
        try:
            with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))
        finally:
            cls.env.stop()

    def setUp(self):
        classifier = patch("newsletter.worker.check_relevance", return_value=(False, 0.95))
        classifier.start()
        self.addCleanup(classifier.stop)
        with connect() as db:
            db.execute("TRUNCATE newsletter_stories,newsletter_jobs,newsletter_sources,newsletter_columns,newsletter_state RESTART IDENTITY CASCADE")
        initialize()
        # Synthetic legacy snapshots have an explicit publication date by default.
        with connect() as db:
            db.execute("ALTER TABLE newsletter_jobs ALTER COLUMN source_published_at SET DEFAULT (now() AT TIME ZONE 'Asia/Riyadh')::date")
        self.watches = {WATCH: {"title": "Fixture source", "url": "https://example.com/news", "paused": False}}
        self.list_overrides = {}
        self.history = {str(1700000000 + i): f"Raw source text {i}" for i in range(3)}
        self.mode = "valid"
        self.fail_snapshot = None
        self.fail_snapshots = set()
        self.requests = []
        self.client_patch = patch("httpx.Client", side_effect=self.http_client)
        self.client_patch.start()
        self.addCleanup(self.client_patch.stop)
        self.api = TestClient(app)
        self.addCleanup(self.api.close)

    def http_client(self, **kwargs):
        return REAL_CLIENT(transport=httpx.MockTransport(self.respond), **kwargs)

    def respond(self, request):
        self.requests.append(request)
        path = request.url.path
        if request.url.host == "cd.test":
            self.assertEqual(request.headers["x-api-key"], "cd-secret")
            if self.mode == "cd-failure":
                return httpx.Response(500, text="cd-secret must never escape")
            if path == "/api/v1/epinews/render":
                payload = json.loads(request.content)
                return httpx.Response(200, json={
                    "url": payload["url"], "title": "Fixture article", "text": "Article facts. " * 30,
                    "source_published_at": local_today().isoformat(),
                    "links": [{"url": f"https://example.com/news/article-{i}", "title": f"Article {i}"}
                              for i in range(3)] if payload["mode"] == "discover" else [],
                })
            if path == "/api/v1/watch":
                if request.method == "POST":
                    self.watches[WATCH].update(json.loads(request.content))
                    return httpx.Response(201, json={"uuid": WATCH})
                # CD 0.50.14's list is abbreviated: notably, it omits paused.
                summaries = {key: {field: value.get(field, "") for field in ("title", "url", "last_error")}
                             if isinstance(value, dict) else value for key, value in self.watches.items()}
                for key, override in self.list_overrides.items():
                    summaries[key].update(override)
                return httpx.Response(200, json=summaries)
            watch_id = path.split("/")[4]
            if request.method == "PUT":
                self.watches[watch_id].update(json.loads(request.content))
                return httpx.Response(200, json={})
            if path == f"/api/v1/watch/{watch_id}":
                return httpx.Response(200, json=self.watches[watch_id])
            if path.endswith("/history"):
                return httpx.Response(200, json={key: "snapshot-path" for key in self.history})
            snapshot = path.rsplit("/", 1)[-1]
            if watch_id == WATCH and (snapshot == self.fail_snapshot or snapshot in self.fail_snapshots):
                return httpx.Response(503, text="cd-secret")
            return httpx.Response(200, text=self.history[snapshot])
        self.assertEqual(str(request.url), "http://model.test/v1/chat/completions")
        self.assertEqual(request.headers["Authorization"], "Bearer llm-secret")
        payload = json.loads(request.content)
        self.assertEqual(payload["model"], "fixture-model")
        self.assertIn("اكتب العنوان والمتن بلغة عربية فصحى واضحة وطبيعية", payload["messages"][0]["content"])
        for rule in ("محرر أخبار الصحة العامة", "المشتبه بها والمحتملة والمؤكدة",
                     "لا تضف نصائح طبية شخصية", "يطابق وصفه الموضوع الرئيسي للخبر بأفضل وجه"):
            self.assertIn(rule, payload["messages"][0]["content"])
        self.assertLessEqual(len(json.loads(payload["messages"][1]["content"])["source_content"]), 40000)
        if self.mode == "provider-failure":
            return httpx.Response(401, text="llm-secret must never escape")
        content = {"headline": "A verified headline", "body": "A factual story.", "column_id": 1}
        if self.mode == "bad-column":
            content["column_id"] = 999
        if self.mode == "string-column":
            content["column_id"] = "1"
        if self.mode == "blank-headline":
            content["headline"] = "  "
        if self.mode == "extra-field":
            content["source_url"] = "https://invented.test"
        return httpx.Response(200, json={"choices": [{"message": {
            "content": "not-json" if self.mode == "bad-json" else json.dumps(content)}}]})

    def test_startup_and_auth_contract(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: initialize(), range(4)))
        with patch.dict(os.environ, {"TYPESAFE_ENABLED": "false", "TYPESAFE_MODEL": "jev-1.13.0", "TYPESAFE_API_KEY": ""}), TestClient(app) as api:
            self.assertEqual(api.get("/health").json(), {"status": "ok"})
            columns = api.get("/api/columns").json()
            self.assertEqual([(row["name"], row["description"]) for row in columns], list(DEFAULT_COLUMNS))
            self.assertEqual(api.get("/api/status").json(), {
                "llm_configured": True, "counts": {"pending": 0, "processing": 0, "failed": 0, "complete": 0, "skipped": 0, "retired": 0},
                "last_sync": None, "sync_error": None,
                "publication": {"enabled": False, "configured": False, "activated_at": None,
                                "counts": {"pending": 0, "processing": 0, "published": 0, "failed": 0, "blocked": 0},
                                "error": None},
                "assessment": {"enabled": False, "historical": True, "automatic_active": True,
                                "configured": False, "model": "jev-1.13.0",
                                "rubric_version": "public-health-significance-v1", "activated_at": None,
                                "counts": {"not_assessed": 0, "pending": 0, "processing": 0,
                                           "complete": 0, "inconclusive": 0, "unavailable": 0, "outdated": 0}},
                "review": {"required": False, "counts": {"pending": 0, "approved": 0, "rejected": 0}},
                "newsletter": {"weekday": None, "epi_week_system": "mmwr", "timezone": "Asia/Riyadh"},
                "source_assessment": {"policy": "source-editorial-v1", "activated_at": None,
                                      "enabled": False, "configured": False, "model": "jev-1.13.0",
                                      "counts": {"not_assessed": 0, "pending": 0, "processing": 0,
                                                 "failed": 0, "inconclusive": 0, "complete": 0},
                                      "legacy_automatic_held": False},
                "screening": {"relevance": True, "legacy_classifier_active": True, "duplicates": False},
        "social": {"configured": False, "error": None, "targets": []}})
            with connect() as db:
                self.assertIsNone(db.execute("SELECT source_assessment_activated_at FROM newsletter_state").fetchone()["source_assessment_activated_at"])
            with patch.dict(os.environ, {"APP_TOKEN": "test-token"}):
                self.assertEqual(api.get("/health").status_code, 200)
                for path in ("status", "columns", "sources", "stories", "jobs"):
                    self.assertEqual(api.get("/api/" + path).status_code, 401)
                    self.assertEqual(api.get("/api/" + path, headers={"Authorization": "Bearer wrong"}).status_code, 401)
                    self.assertEqual(api.get("/api/" + path, headers={"Authorization": "Bearer test-token"}).status_code, 200)
                self.assertEqual(api.post("/api/sync").status_code, 401)

    def test_bounded_idempotent_capture_and_out_of_order(self):
        self.history = {str(1700000000 + i): f"Raw {i}" for i in range(61)}
        for count in (25, 50, 61, 61):
            self.assertEqual(self.api.post("/api/sync").status_code, 200)
            with connect() as db:
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_jobs").fetchone()["n"], count)
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_events WHERE event='capture_saved'").fetchone()["n"], count)
        self.history["1600000000"] = "Older, previously unavailable snapshot"
        sync_sources()
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_jobs").fetchone()["n"], 62)
            self.assertEqual(db.execute("SELECT raw_content FROM newsletter_jobs WHERE snapshot_id='1600000000'").fetchone()["raw_content"], self.history["1600000000"])
        source = self.api.get("/api/sources").json()[0]
        self.assertEqual(set(source), {"id", "title", "url", "enabled", "last_capture", "error"})
        self.assertIsNotNone(source["last_capture"])
        self.assertIsNone(self.api.get("/api/status").json()["sync_error"])

    def test_sync_lock_and_partial_failure_recovery(self):
        with connect() as db:
            db.execute("SELECT pg_advisory_lock(710302)")
            self.assertIn("already running", sync_sources())
            self.assertEqual(self.requests, [])
        self.fail_snapshot = "1700000001"
        self.assertEqual(self.api.post("/api/sync").status_code, 502)
        self.assertEqual(len(self.api.get("/api/jobs").json()), 2)
        self.assertIsNotNone(self.api.get("/api/status").json()["sync_error"])
        self.assertIsNotNone(self.api.get("/api/sources").json()[0]["error"])
        self.fail_snapshot = None
        sync_sources()
        self.assertEqual(len(self.api.get("/api/jobs").json()), 3)
        self.assertIsNone(self.api.get("/api/sources").json()[0]["error"])
        self.mode = "cd-failure"
        response = self.api.post("/api/sync")
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("cd-secret", response.text)
        self.mode = "valid"
        self.watches[WATCH] = ["malformed-provider-secret"]
        response = self.api.post("/api/sync")
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("malformed-provider-secret", response.text)

    def test_watch_details_are_authoritative(self):
        self.watches[WATCH].update(title="Authoritative title", url="https://example.com/authoritative", paused=True)
        self.list_overrides[WATCH] = {"title": "Stale title", "url": "https://example.com/stale"}
        sync_sources()
        source = self.api.get("/api/sources").json()[0]
        self.assertFalse(source["enabled"])
        self.assertEqual((source["title"], source["url"]),
                         ("Authoritative title", "https://example.com/authoritative"))
        self.assertEqual(self.api.get("/api/jobs").json(), [])
        self.watches[WATCH]["paused"] = False
        sync_sources()
        self.assertTrue(self.api.get("/api/sources").json()[0]["enabled"])
        with connect() as db:
            job = db.execute("SELECT source_title,source_url FROM newsletter_jobs LIMIT 1").fetchone()
        self.assertEqual(job, {"source_title": "Authoritative title", "source_url": "https://example.com/authoritative"})

    def test_deleted_watches_are_hidden_without_losing_history(self):
        other_watch = str(uuid4())
        self.watches[other_watch] = {"title": "Other source", "url": "https://example.com/other", "paused": False}
        sync_sources()
        self.assertTrue(process_one())
        story = self.api.get("/api/stories").json()[0]
        edited = {"headline": "Editorial headline", "body": "Preserved editorial body", "column_id": 2}
        self.assertEqual(self.api.patch(f"/api/stories/{story['id']}", json=edited).status_code, 410)
        watch = self.watches.pop(WATCH)
        self.assertEqual(self.api.post("/api/sync").status_code, 200)
        self.assertEqual([row["id"] for row in self.api.get("/api/sources").json()], [other_watch])
        self.assertEqual(self.api.patch(f"/api/sources/{WATCH}", json={"enabled": True}).status_code, 404)
        self.watches.clear()
        sync_sources()
        initialize()  # Membership must survive service startup.
        self.assertEqual(self.api.get("/api/sources").json(), [])
        self.assertFalse(process_one())
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_jobs").fetchone()["n"], 6)
        final = self.api.get("/api/stories").json()[0]
        self.assertEqual(final, story)
        self.watches[WATCH] = watch
        sync_sources()
        self.assertEqual([row["id"] for row in self.api.get("/api/sources").json()], [WATCH])
        self.assertTrue(process_one())

    def test_failed_or_invalid_watch_lists_do_not_remove_sources(self):
        sync_sources()
        self.mode = "cd-failure"
        self.assertEqual(self.api.post("/api/sync").status_code, 502)
        self.assertEqual([row["id"] for row in self.api.get("/api/sources").json()], [WATCH])
        self.mode = "valid"
        watch = self.watches.pop(WATCH)
        for invalid in ([], {str(uuid4()): {}, "invalid-uuid": {}}, {str(uuid4()): []}):
            with self.subTest(response=invalid), patch("newsletter.services.cd_request") as request:
                request.return_value.json.return_value = invalid
                self.assertEqual(self.api.post("/api/sync").status_code, 502)
            self.assertEqual([row["id"] for row in self.api.get("/api/sources").json()], [WATCH])
        self.watches[WATCH] = {**watch, "paused": "invalid"}
        self.assertEqual(self.api.post("/api/sync").status_code, 502)
        self.assertEqual([row["id"] for row in self.api.get("/api/sources").json()], [WATCH])

    def test_upstream_watch_error_survives_successful_history(self):
        self.list_overrides[WATCH] = {"last_error": "https://user:credential-secret@example.com failed " * 1000}
        for paused in (False, True):
            self.watches[WATCH]["paused"] = paused
            self.assertEqual(self.api.post("/api/sync").status_code, 502)
            source = self.api.get("/api/sources").json()[0]
            self.assertTrue(source["error"])
            self.assertLess(len(source["error"]), 200)
            self.assertNotIn("credential-secret", source["error"])
            self.assertIsNotNone(self.api.get("/api/status").json()["sync_error"])
        self.assertEqual(len(self.api.get("/api/jobs").json()), 3)
        self.list_overrides[WATCH]["last_error"] = ""
        sync_sources()
        self.assertIsNone(self.api.get("/api/sources").json()[0]["error"])

    def test_broken_snapshots_rotate_without_starving_other_captures(self):
        self.history = {str(1700000000 + i): f"Raw {i}" for i in range(62)}
        self.fail_snapshots = set(list(self.history)[:51])
        other_watch = str(uuid4())
        self.watches[other_watch] = {"title": "Healthy source", "url": "https://example.com/healthy", "paused": False}
        for _ in range(4):
            self.requests.clear()
            self.assertEqual(self.api.post("/api/sync").status_code, 502)
            for watch_id in (WATCH, other_watch):
                attempted = [r for r in self.requests if f"/{watch_id}/history/" in r.url.path]
                self.assertLessEqual(len(attempted), 25)
            initialize()  # Cursor must survive startup rather than live in process memory.
        with connect() as db:
            counts = {str(row["source_id"]): row["n"] for row in db.execute(
                "SELECT source_id,count(*) AS n FROM newsletter_jobs GROUP BY source_id")}
        self.assertEqual(counts, {WATCH: 11, other_watch: 62})
        # Broken identities remain eligible and are captured once they recover.
        self.fail_snapshots.clear()
        for _ in range(3):
            sync_sources()
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_jobs").fetchone()["n"], 124)

    def test_nul_content_normalized_and_database_failure_propagates(self):
        self.history = {"1700000000": "Before\x00after\n", "1700000001": "Following capture"}
        original_execute = psycopg.Connection.execute

        def unavailable(db, query, *args, **kwargs):
            if "INSERT INTO newsletter_jobs" in str(query):
                raise psycopg.OperationalError("Controlled database outage")
            return original_execute(db, query, *args, **kwargs)

        with patch.object(psycopg.Connection, "execute", new=unavailable):
            with self.assertRaises(psycopg.OperationalError):
                sync_sources()
            self.assertEqual(self.api.post("/api/sync").status_code, 503)
        sync_sources()
        with connect() as db:
            rows = db.execute("SELECT raw_content FROM newsletter_jobs ORDER BY snapshot_id").fetchall()
        self.assertEqual([row["raw_content"] for row in rows], ["Before\ufffdafter\n", "Following capture"])

    def test_sources_create_toggle_validate(self):
        for url in ("http://127.0.0.1", "http://10.0.0.1", "https://u:secret@example.com"):
            response = self.api.post("/api/sources", json={"url": url, "title": "bad"})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("secret", response.text)
        original_resolve = socket.getaddrinfo

        def resolve(host, *args, **kwargs):
            if host == "example.com":
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
            return original_resolve(host, *args, **kwargs)

        with patch("newsletter.services.socket.getaddrinfo", side_effect=resolve):
            response = self.api.post("/api/sources", json={"url": "https://example.com/news", "title": "Created"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["id"], WATCH)
        self.assertEqual(self.api.patch(f"/api/sources/{WATCH}", json={"enabled": "false"}).status_code, 422)
        self.assertFalse(self.api.patch(f"/api/sources/{WATCH}", json={"enabled": False}).json()["enabled"])
        sync_sources()
        self.assertFalse(process_one())
        self.assertEqual(self.api.get("/api/jobs").json(), [])
        self.assertTrue(self.api.patch(f"/api/sources/{WATCH}", json={"enabled": True}).json()["enabled"])
        sync_sources()
        self.assertEqual(len(self.api.get("/api/jobs").json()), 3)
        self.assertEqual(self.api.patch("/api/sources/not-uuid", json={"enabled": True}).status_code, 422)
        self.assertEqual(self.api.patch(f"/api/sources/{uuid4()}", json={"enabled": True}).status_code, 404)

    def test_model_validation_and_bounded_input(self):
        job = {"source_title": "Source", "source_url": "https://example.com", "raw_content": "a" * 50000}
        columns = [{"id": 1, "name": "Technology", "description": ""}]
        self.assertEqual(generate_story(job, columns).column_id, 1)
        for mode in ("bad-json", "bad-column", "string-column", "blank-headline", "extra-field", "provider-failure"):
            self.mode = mode
            with self.subTest(mode=mode), self.assertRaises(ServiceError) as error:
                generate_story(job, columns)
            self.assertNotIn("llm-secret", str(error.exception))

    def test_endpoint_environment_variations(self):
        self.client_patch.stop()
        with patch.dict(os.environ, {"LLM_BASE_URL": "http://[invalid-secret"}):
            with self.assertRaises(ServiceError) as error:
                generate_story({"source_title": "a", "source_url": "b", "raw_content": "c"}, [])
            self.assertNotIn("invalid-secret", str(error.exception))
        with patch.dict(os.environ, {"CHANGEDETECTION_URL": "http://[invalid-secret"}):
            response = self.api.post("/api/sync")
            self.assertEqual(response.status_code, 502)
            self.assertNotIn("invalid-secret", response.text)
        # Default CD URL and optional API key use the same API conventions.
        from newsletter.services import cd_request
        with patch.dict(os.environ, {}, clear=True):
            with REAL_CLIENT(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={}))) as client:
                response = cd_request(client, "GET", "")
                self.assertEqual(str(response.request.url), "http://changedetection:5000/api/v1/watch")
                self.assertEqual(response.request.headers["x-api-key"], "")

    def test_worker_retry_retains_generation_snapshot(self):
        self.history = {"1700000000": "Preserved input"}
        sync_sources()
        self.mode = "provider-failure"
        self.assertTrue(process_one())
        job = self.api.get("/api/jobs").json()[0]
        self.assertEqual(set(job), {"id", "source_title", "source_url", "status", "attempts", "error", "created_at", "relevance",
                                   "acquisition_policy", "acquisition_phase", "acquisition_attempts", "acquisition_cycle_attempts",
                                   "acquisition_failure_code", "acquisition_method", "available_at",
                                   "assessment_policy", "source_assessment_id", "source_assessment_status",
                                   "source_assessment_reason", "source_assessment_outcome", "legacy_held"})
        self.assertIsNone(job["assessment_policy"])
        self.assertIsNone(job["source_assessment_id"])
        self.assertIsNone(job["source_assessment_status"])
        self.assertIsNone(job["source_assessment_reason"])
        self.assertIsNone(job["source_assessment_outcome"])
        self.assertFalse(job["legacy_held"])
        self.assertEqual((job["status"], job["attempts"]), ("failed", 1))
        self.assertNotIn("llm-secret", job["error"])
        self.assertFalse(process_one())  # Backoff is persisted, not an in-memory sleep.
        self.assertEqual(self.api.post(f"/api/jobs/{job['id']}/retry").status_code, 200)
        self.mode = "valid"
        self.assertTrue(process_one())
        story = self.api.get("/api/stories").json()[0]
        self.assertEqual(set(story), {"id", "job_id", "column_id", "headline", "body", "revision", "assessment", "feedback", "review_status", "reviewed_at", "source_title", "source_url", "created_at", "captured_at", "source_published_at",
                                    "publication_status", "ghost_post_id", "publication_url", "publication_error", "publication_revision", "published_revision", "assessment_hold_id", "assessment_hold_reason",
                                "ghost_status", "image_url", "social", "assessment_policy", "source_assessment_id",
                            "duplicate_score", "duplicate_story_id", "duplicate_headline"})
        self.assertIsNone(story["assessment_hold_id"])
        self.assertIsNone(story["assessment_policy"])
        self.assertIsNone(story["source_assessment_id"])
        self.assertIsNone(story["assessment_hold_reason"])
        self.assertEqual(datetime.fromisoformat(story["captured_at"]).timestamp(), 1700000000)
        self.assertEqual(story["source_published_at"], local_today().isoformat())
        self.assertNotEqual(story["captured_at"], story["created_at"])
        edited = {"headline": "Editor headline", "body": "Editor body", "column_id": 2}
        response = self.api.patch(f"/api/stories/{story['id']}", json=edited)
        self.assertEqual(response.status_code, 410)
        self.assertIn("Ghost", response.json()["detail"])
        self.assertEqual(self.api.get("/api/stories").json()[0], story)
        self.assertEqual(self.api.post(f"/api/jobs/{job['id']}/retry").status_code, 409)
        self.assertEqual(self.api.patch(f"/api/stories/{story['id']}", json={**edited, "column_id": 999}).status_code, 410)
        self.assertEqual(self.api.patch(f"/api/stories/{story['id']}", json={**edited, "headline": " "}).status_code, 410)
        # Even an administratively requeued completed job must retain its snapshot.
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET status='pending',available_at=now()")
        self.assertFalse(process_one())
        initialize()
        sync_sources()
        final = self.api.get("/api/stories").json()
        self.assertEqual(len(final), 1)
        self.assertEqual(final[0], story)
        with connect() as db:
            self.assertEqual(db.execute("SELECT raw_content FROM newsletter_jobs").fetchone()["raw_content"], "Preserved input")
        events = self.api.get(f"/api/jobs/{job['id']}/events").json()
        self.assertEqual([e["event"] for e in events], [
            "capture_saved", "generation_started", "llm_started", "generation_failed", "generation_retry_requested",
            "generation_started", "llm_started", "generation_completed", "generation_retired"])
        self.assertEqual([e["attempt"] for e in events if e["event"] == "generation_started"], [1, 2])
        self.assertEqual(story["job_id"], job["id"])
        self.assertNotIn("llm-secret", json.dumps(events))
        self.assertEqual([e["id"] for e in events], sorted(e["id"] for e in events))
        self.assertTrue(all(set(e) == {"id", "created_at", "event", "attempt", "revision", "detail"} for e in events))

    def test_generation_retires_after_one_retry_and_preserves_evidence(self):
        self.history = {"1700000000": "Preserved input"}
        sync_sources()
        self.mode = "provider-failure"
        self.assertTrue(process_one())
        job = self.api.get("/api/jobs").json()[0]
        self.assertEqual((job["status"], job["attempts"]), ("failed", 1))
        self.assertFalse(process_one())
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET available_at=now()")
        self.assertTrue(process_one())
        retired = self.api.get("/api/jobs").json()[0]
        self.assertEqual((retired["status"], retired["attempts"]), ("retired", 2))
        self.assertEqual(retired["error"], job["error"])
        requests = len(self.requests)
        self.assertFalse(process_one())
        self.assertFalse(process_one(job_id=job["id"]))
        self.assertEqual(len(self.requests), requests)
        self.assertEqual(self.api.post(f"/api/jobs/{job['id']}/retry").status_code, 409)
        initialize()
        sync_sources()
        with connect() as db:
            row = db.execute("SELECT * FROM newsletter_jobs").fetchone()
        self.assertEqual((row["status"], row["attempts"], row["raw_content"]), ("retired", 2, "Preserved input"))
        self.assertIsNone(row["claim_token"])
        self.assertIsNone(row["lease_until"])
        self.assertEqual(self.api.get("/api/status").json()["counts"]["retired"], 1)
        events = self.api.get(f"/api/jobs/{job['id']}/events").json()
        self.assertEqual([e["event"] for e in events].count("generation_retired"), 1)
        self.assertEqual(events[-1]["attempt"], 2)

    def test_exhausted_jobs_retire_but_live_claims_and_completed_jobs_survive(self):
        self.history = {str(1700000000 + i): f"Saved input {i}" for i in range(6)}
        sync_sources()
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET status='failed',attempts=7,error='Original failure' WHERE id=1")
            db.execute("UPDATE newsletter_jobs SET status='pending',attempts=2 WHERE id=2")
            db.execute("""UPDATE newsletter_jobs SET status='processing',attempts=2,claim_token=%s,
                lease_until=now()-interval '1 second' WHERE id=3""", (uuid4(),))
            live_token = uuid4()
            db.execute("""UPDATE newsletter_jobs SET status='processing',attempts=2,claim_token=%s,
                lease_until=now()+interval '5 minutes' WHERE id=4""", (live_token,))
            db.execute("UPDATE newsletter_jobs SET status='complete',attempts=3 WHERE id=5")
            db.execute("UPDATE newsletter_jobs SET status='skipped',attempts=2 WHERE id=6")
        for job_id in (1, 2, 3, 4, 5, 6):
            self.assertEqual(self.api.post(f"/api/jobs/{job_id}/retry").status_code, 409)
        with patch("newsletter.worker.llm_configured", return_value=False):
            self.assertFalse(process_one())
            self.assertFalse(process_one())
        with connect() as db:
            jobs = db.execute("SELECT * FROM newsletter_jobs ORDER BY id").fetchall()
        self.assertEqual([j["status"] for j in jobs], ["retired", "retired", "retired", "processing", "complete", "skipped"])
        self.assertEqual(jobs[0]["error"], "Original failure")
        self.assertEqual(jobs[3]["claim_token"], live_token)
        for job_id in (1, 2, 3):
            self.assertEqual(self.api.get(f"/api/jobs/{job_id}/events").json()[-1]["event"], "generation_retired")

    def test_second_expired_attempt_cannot_write_after_retirement(self):
        self.history = {"1700000000": "Saved input"}
        sync_sources()
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET attempts=1")
        from newsletter.services import StoryInput
        def expire_and_retire(job, columns):
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET lease_until=now()-interval '1 second'")
            self.assertFalse(process_one())
            return StoryInput(headline="Stale worker", body="Stale body", column_id=1)
        with patch("newsletter.worker.generate_story", side_effect=expire_and_retire):
            self.assertTrue(process_one())
        self.assertEqual(self.api.get("/api/stories").json(), [])
        job = self.api.get("/api/jobs").json()[0]
        self.assertEqual((job["status"], job["attempts"]), ("retired", 2))
        self.assertEqual(self.api.get("/api/jobs/1/events").json()[-1]["event"], "generation_retired")

    def test_retired_status_migrates_existing_schema_without_changing_jobs(self):
        self.history = {"1700000000": "Saved input"}
        sync_sources()
        with connect() as db:
            db.execute("ALTER TABLE newsletter_jobs DROP CONSTRAINT newsletter_jobs_status_check")
            db.execute("""ALTER TABLE newsletter_jobs ADD CONSTRAINT newsletter_jobs_status_check
                CHECK (status IN ('pending','processing','failed','complete','skipped'))""")
            before = db.execute("SELECT * FROM newsletter_jobs").fetchall()
        initialize()
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_jobs").fetchall(), before)
            db.execute("UPDATE newsletter_jobs SET status='retired',attempts=2")
        initialize()
        self.assertEqual(self.api.get("/api/jobs").json()[0]["status"], "retired")

    def test_events_auth_not_found_and_no_invented_history(self):
        self.history = {"1700000000": "Source"}
        sync_sources()
        with connect() as db:
            db.execute("DELETE FROM newsletter_events")
        initialize()
        path = "/api/jobs/1/events"
        with patch.dict(os.environ, {"APP_TOKEN": "test-token"}):
            self.assertEqual(self.api.get(path).status_code, 401)
            self.assertEqual(self.api.get(path, headers={"Authorization": "Bearer wrong"}).status_code, 401)
            self.assertEqual(self.api.get(path, headers={"Authorization": "Bearer test-token"}).json(), [])
        self.assertEqual(self.api.get("/api/jobs/999/events").status_code, 404)
        self.assertEqual(self.api.get("/api/jobs/not-int/events").status_code, 422)

    def test_capture_event_failure_rolls_back_new_snapshot(self):
        self.history = {"1700000000": "Source"}
        with connect() as db:
            db.execute("""CREATE FUNCTION reject_capture_event() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'test rollback'; END $$""")
            db.execute("""CREATE TRIGGER reject_capture_event BEFORE INSERT ON newsletter_events
                FOR EACH ROW EXECUTE FUNCTION reject_capture_event()""")
        try:
            with self.assertRaises(psycopg.Error):
                sync_sources()
            with connect() as db:
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_jobs").fetchone()["n"], 0)
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_events").fetchone()["n"], 0)
        finally:
            with connect() as db:
                db.execute("DROP TRIGGER reject_capture_event ON newsletter_events")
                db.execute("DROP FUNCTION reject_capture_event()")
        sync_sources()
        sync_sources()
        job = self.api.get("/api/jobs").json()[0]
        self.assertEqual([e["event"] for e in self.api.get(f"/api/jobs/{job['id']}/events").json()], ["capture_saved"])

    def test_missing_llm_and_expired_claims(self):
        sync_sources()
        with patch.dict(os.environ, {"LLM_API_KEY": ""}):
            self.assertFalse(process_one())
            self.assertFalse(self.api.get("/api/status").json()["llm_configured"])
            self.assertEqual(self.api.get("/api/status").json()["counts"]["pending"], 3)
        with connect() as db:
            db.execute("""UPDATE newsletter_jobs SET status='processing',claim_token=%s,
                lease_until=now()-interval '1 second',attempts=1 WHERE id=1""", (uuid4(),))
        self.assertTrue(process_one())
        with connect() as db:
            job = db.execute("SELECT * FROM newsletter_jobs WHERE id=1").fetchone()
            # Recovery makes it eligible again, without resetting attempt history.
            while job["status"] != "complete":
                self.assertTrue(process_one())
                job = db.execute("SELECT * FROM newsletter_jobs WHERE id=1").fetchone()
            self.assertEqual(job["attempts"], 2)
            recovered = db.execute("SELECT attempt FROM newsletter_events WHERE job_id=1 AND event='generation_recovered'").fetchall()
            self.assertEqual(recovered, [{"attempt": 1}])
            self.assertIsNone(job["claim_token"])
            db.execute("""UPDATE newsletter_jobs SET status='processing',claim_token=%s,
                lease_until=now()+interval '5 minutes' WHERE id=2""", (uuid4(),))
        self.assertEqual(self.api.post("/api/jobs/2/retry").status_code, 409)
        self.assertEqual(self.api.post("/api/jobs/999/retry").status_code, 404)

    def test_concurrent_workers_and_stale_claim_fencing(self):
        self.history = {"1700000000": "One snapshot"}
        sync_sources()
        entered = threading.Event()
        release = threading.Event()
        from newsletter.services import StoryInput

        def slow_model(job, columns):
            entered.set()
            self.assertTrue(release.wait(10))
            return StoryInput(headline="Old worker", body="Stale body", column_id=1)

        with patch("newsletter.worker.generate_story", side_effect=slow_model), ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(process_one)
            self.assertTrue(entered.wait(10))
            self.assertFalse(process_one())
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET lease_until=now()-interval '1 second'")
            self.assertEqual(self.api.post("/api/jobs/1/retry").status_code, 200)
            release.set()
            self.assertTrue(first.result(timeout=10))
        self.assertEqual(self.api.get("/api/stories").json(), [])
        self.assertEqual([e["event"] for e in self.api.get("/api/jobs/1/events").json()],
                         ["capture_saved", "generation_started", "llm_started", "generation_retry_requested"])
        process_one()
        self.assertEqual(len(self.api.get("/api/stories").json()), 1)

    def test_expired_generation_failure_cannot_record_outcome(self):
        self.history = {"1700000000": "Source"}
        sync_sources()
        def expire(job, columns):
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (job["id"],))
            raise ServiceError("untrusted-provider-secret")
        with patch("newsletter.worker.generate_story", side_effect=expire):
            process_one()
        self.assertEqual([e["event"] for e in self.api.get("/api/jobs/1/events").json()],
                         ["capture_saved", "generation_started", "llm_started"])
        with patch("newsletter.worker.llm_configured", return_value=False):
            process_one()
        self.assertEqual(self.api.get("/api/jobs/1/events").json()[-1]["event"], "generation_recovered")

    def test_column_guards_and_not_found(self):
        response = self.api.post("/api/columns", json={"name": "Culture", "description": "Arts"})
        self.assertEqual(response.status_code, 201)
        column_id = response.json()["id"]
        self.assertEqual(self.api.patch(f"/api/columns/{column_id}", json={"name": "Arts", "description": "Culture"}).status_code, 200)
        self.assertEqual(self.api.post("/api/columns", json={"name": "Arts"}).status_code, 409)
        sync_sources()
        process_one()
        self.assertEqual(self.api.delete("/api/columns/1").status_code, 409)
        for item in (*range(2, len(DEFAULT_COLUMNS) + 1), column_id):
            self.assertEqual(self.api.delete(f"/api/columns/{item}").status_code, 200)
        self.assertEqual(self.api.delete("/api/columns/1").status_code, 409)
        initialize()
        self.assertEqual(len(self.api.get("/api/columns").json()), 1)
        self.assertEqual(self.api.delete("/api/columns/999").status_code, 404)
        self.assertEqual(self.api.patch("/api/columns/999", json={"name": "Missing"}).status_code, 404)
        self.assertEqual(self.api.patch("/api/stories/999", json={"headline": "Missing", "body": "Body", "column_id": 1}).status_code, 410)

    def test_real_entrypoints_and_restart_persistence(self):
        self.client_patch.stop()
        self.watches[WATCH]["fetch_backend"] = "html_requests"
        self.history = {"1700000000": "Real HTTP fixture source content"}
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                host = "model.test" if self.path.startswith("/v1/") else "cd.test"
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                request = httpx.Request(self.command, f"http://{host}{self.path}",
                                        headers=dict(self.headers), content=body)
                response = owner.respond(request)
                self.send_response(response.status_code)
                for key, value in response.headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(response.content)

            do_POST = do_GET

            def log_message(self, *args):
                pass

        fixture = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server_thread = threading.Thread(target=fixture.serve_forever, daemon=True)
        server_thread.start()
        self.addCleanup(fixture.server_close)
        self.addCleanup(fixture.shutdown)
        with socket.socket() as port_socket:
            port_socket.bind(("127.0.0.1", 0))
            port = port_socket.getsockname()[1]
        fixture_url = f"http://127.0.0.1:{fixture.server_port}"
        env = {**os.environ, "CHANGEDETECTION_URL": fixture_url,
               "LLM_BASE_URL": fixture_url + "/v1", "POLL_INTERVAL_SECONDS": "0.05",
               "ASSESSMENT_ENABLED": "true", "TYPESAFE_MODEL": "jev-1.13.0", "TYPESAFE_API_KEY": "synthetic-source-key",
               "APP_TOKEN": "process-test"}
        processes = []

        def start(command):
            process = subprocess.Popen([sys.executable, *command], env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            processes.append(process)
            return process

        def stop(process):
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

        self.addCleanup(lambda: [stop(process) for process in processes if process.poll() is None])
        backend_command = ["-m", "uvicorn", "newsletter.app:app", "--host", "0.0.0.0", "--port", str(port)]

        def wait_for(client, path, predicate):
            # Source decisions run independently; deferred jobs become ready after 30 seconds.
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                try:
                    response = client.get(path)
                    if response.status_code == 200 and predicate(response.json()):
                        return response.json()
                except httpx.TransportError:
                    pass
                time.sleep(0.05)
            self.fail(f"Timed out waiting for {path}; process exits: {[p.poll() for p in processes]}")

        backend = start(backend_command)
        worker_command = ["-c", "from unittest.mock import patch; import httpx2, runpy; "
                          "from newsletter import source_assessment as a; from test_source_assessment import payload; "
                          "transport=httpx2.MockTransport(lambda request: httpx2.Response(200,json=payload())); "
                          "assess=a.assess; p=patch.object(a,'assess',side_effect=lambda row: assess(row,transport=transport)); "
                          "p.start(); classifier=patch('newsletter.screening.check_relevance', "
                          "side_effect=AssertionError('automatic classifier called')); classifier.start(); "
                          "runpy.run_module('newsletter.worker', run_name='__main__')"]
        worker = start(worker_command)
        with REAL_CLIENT(base_url=f"http://127.0.0.1:{port}", timeout=1,
                         headers={"Authorization": "Bearer process-test"}) as client:
            wait_for(client, "/health", lambda result: result["status"] == "ok")
            stories = wait_for(client, "/api/stories", lambda result: len(result) == 3)
            self.assertEqual({story["source_url"] for story in stories},
                             {f"https://example.com/news/article-{i}" for i in range(3)})
            self.assertTrue(all(story["assessment_policy"] == "source-editorial-v1" and
                                story["source_assessment_id"] is not None for story in stories))
            state = client.get("/api/status").json()
            self.assertIsNotNone(state["source_assessment"]["activated_at"])
            self.assertFalse(state["screening"]["legacy_classifier_active"])
            self.assertFalse(state["assessment"]["automatic_active"])
            with connect() as db:
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments").fetchone()["n"], 0)
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_source_assessments WHERE eligible").fetchone()["n"], 3)
            story = stories[0]
            edit = {"headline": "Persisted editor headline", "body": "Persisted body", "column_id": 2}
            self.assertEqual(client.patch(f"/api/stories/{story['id']}", json=edit).status_code, 410)
            stop(worker)
            stop(backend)
            start(backend_command)
            start(worker_command)
            persisted_stories = wait_for(client, "/api/stories", lambda result: len(result) == 3)
            self.assertEqual({item["id"] for item in persisted_stories}, {item["id"] for item in stories})
            persisted = next(item for item in persisted_stories if item["id"] == story["id"])
            self.assertEqual(persisted, story)
            state = wait_for(client, "/api/status", lambda result: result["counts"]["complete"] == 3)
            self.assertIsNone(state["sync_error"])


if __name__ == "__main__":
    unittest.main()
