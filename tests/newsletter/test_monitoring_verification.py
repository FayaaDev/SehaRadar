"""Synthetic HTTP + isolated schema; run in disposable epinews-smoke Docker."""

import hashlib
import json
import os
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from newsletter import db, monitoring as api, monitoring_verification as verify


class VerificationHTTP(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.post = {"id": "a" * 24, "status": "draft", "title": "Edited headline", "updated_at": "2026-10-23T00:00:00Z",
                     "feature_image": "https://example.test/content/images/a.png", "feature_image_caption": "Caption<br>Credit"}
        self.watch = {"paused": False, "time_between_check": {"hours": 3}}
        self.http_status = 200
        self.ghost_override = None
        self.requests = []
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                test.requests.append((self.command, self.path))
                body = test.watch
                if "/ghost/" in self.path:
                    body = test.ghost_override if test.ghost_override is not None else {"posts": [test.post]}
                self.send_response(test.http_status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        base = "http://127.0.0.1:" + str(self.server.server_port)
        env = patch.dict(os.environ, {"GHOST_API_URL": base, "GHOST_PUBLIC_URL": "https://example.test",
            "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64, "CHANGEDETECTION_URL": base,
            "CHANGEDETECTION_API_KEY": "synthetic", "DISCOVERY_INTERVAL_HOURS": "2"})
        env.start()
        self.addCleanup(env.stop)
        self.client = httpx.Client(timeout=2, trust_env=False)
        self.addCleanup(self.client.close)
        self.row = {"ghost_id": self.post["id"], "image_policy": "telegram-upload-v1", "receipt_id": 7,
            "receipt_status": "accepted",
            "source_image": b"saved-image", "has_source_image": True,
            "image_sha256": hashlib.sha256(b"saved-image").hexdigest(),
            "image_url": self.post["feature_image"], "caption": "Caption", "credit": "Credit"}

    def test_delivery_edit_delete_and_failure_are_separate_reads(self):
        for status in ("draft", "published", "scheduled", "draft"):
            self.post["status"] = status
            result, ok = verify.verify_ghost(self.client, self.row, now=self.now)
            self.assertTrue(ok)
            self.assertEqual(result["ghost_verification"]["status"], status)
            self.assertEqual(result["image_verification"]["status"], "associated")
            self.assertTrue(result["image_verification"]["saved_digest_matches"])
            self.assertEqual(result["image_verification"]["receipt_association"], "verified")
            self.assertFalse(result["image_verification"]["bytes_verified"])
        self.http_status = 404
        result, ok = verify.verify_ghost(self.client, self.row, now=self.now)
        self.assertTrue(ok)
        self.assertEqual(result["ghost_verification"]["status"], "absent")
        for code in (403, 500):
            self.http_status = code
            result, ok = verify.verify_ghost(self.client, self.row, now=self.now)
            self.assertFalse(ok)
            self.assertIsNone(result["ghost_verification"]["verified_at"])
        self.assertEqual({method for method, _ in self.requests}, {"GET"})

    def test_malformed_read_is_not_deletion_or_missing_image(self):
        for body in ({"posts": []}, {"posts": [None]}, {"posts": [dict(self.post, id="b" * 24)]},
                     {"posts": [{key: value for key, value in self.post.items() if key != "feature_image"}]}):
            self.ghost_override = body
            result, ok = verify.verify_ghost(self.client, self.row, now=self.now)
            self.assertFalse(ok)
            self.assertEqual(result["ghost_verification"]["status"], "unknown")
            self.assertEqual(result["image_verification"]["status"], "unknown")

    def test_image_credit_digest_preservation_and_removal_ambiguity(self):
        self.post["feature_image_caption"] = "Caption without credit"
        self.assertEqual(verify.verify_image(self.row, self.post)["status"], "metadata_mismatch")
        self.post["feature_image_caption"] = "Caption<br>Credit"
        self.row["image_sha256"] = "0" * 64
        self.assertEqual(verify.verify_image(self.row, self.post)["status"], "metadata_mismatch")
        self.post["feature_image"] = "https://example.test/content/images/editor.png"
        self.assertEqual(verify.verify_image(self.row, self.post)["status"], "editor_image_preserved")
        self.post["feature_image"] = None
        result = verify.verify_image(self.row, self.post)
        self.assertEqual(result["status"], "missing_after_checkpoint")
        self.assertIn("or", result["removal"])
        self.post["feature_image_caption"] = None
        result = verify.verify_image({"image_completed": True}, self.post)
        self.assertEqual(result["status"], "missing")
        self.assertEqual(result["removal"], "never_present_or_unrecorded_removal")

    def test_source_generated_and_legacy_image_policies(self):
        self.post["feature_image_caption"] = "المصدر: Source"
        source = {"image_policy": "source-first-v1", "has_source_image": True,
                  "image_url": self.post["feature_image"], "source_title": "Source"}
        self.assertEqual(verify.verify_image(source, self.post)["status"], "associated")
        self.post["feature_image_caption"] = verify.publication.ILLUSTRATION_LABEL
        for row in (source | {"source_image_rejected": True, "image_attempted": True},
                    {"image_url": self.post["feature_image"]}):
            self.assertEqual(verify.verify_image(row, self.post)["status"], "associated")
        self.post["feature_image_caption"] = "Caption<br>Credit"
        self.assertEqual(verify.verify_image(self.row | {"source_image": None}, self.post)["status"],
                         "saved_identity_unverified")
        self.assertEqual(verify.verify_image(self.row | {"receipt_status": "preserved"}, self.post)["receipt_association"],
                         "not_applied_preserved")

    def test_source_detail_cadence_retry_paused_and_invalid_detail(self):
        row = {"id": uuid4(), "present": True, "article_mode": True, "discovery_failed": True,
               "discovery_checked_at": self.now, "last_discovery": self.now - timedelta(days=1)}
        result = verify.verify_source(self.client, row, now=self.now)
        self.assertEqual(result["cadence_seconds"], 7200)
        self.assertEqual(result["effective_cadence_seconds"], 3600)
        self.assertEqual(result["watch_cadence_seconds"], 10800)
        self.assertEqual(result["next_due_at"], verify._stamp(self.now + timedelta(hours=1)))
        legacy = verify.verify_source(self.client, row | {"article_mode": False}, now=self.now)
        self.assertIsNone(legacy["cadence_seconds"])
        self.assertEqual(legacy["cadence_basis"], "watch_snapshot_mode")
        self.watch["paused"] = True
        result = verify.verify_source(self.client, row, now=self.now)
        self.assertFalse(result["enabled"])
        self.assertIsNone(result["next_due_at"])
        with patch.dict(os.environ):
            os.environ.pop("DISCOVERY_INTERVAL_HOURS")
            result = verify.verify_source(self.client, row, now=self.now)
            self.assertIsNone(result["cadence_seconds"])
            self.assertEqual(result["cadence_basis"], "worker_config_unavailable")
        del self.watch["paused"]
        with self.assertRaises(ValueError):
            verify.verify_source(self.client, row, now=self.now)

    def test_independent_mysql_read_and_redacted_failure(self):
        connector = MagicMock()
        conn = connector.return_value.__enter__.return_value
        with patch.dict(os.environ, {"MONITORING_MYSQL_HOST": "mysql", "MONITORING_MYSQL_USER": "reader",
                "MONITORING_MYSQL_PASSWORD": "synthetic-secret", "MONITORING_MYSQL_DATABASE": "ghost"}):
            result = verify.mysql_probe(mysql_connect=connector, now=self.now)
            self.assertEqual(result["events"][0]["outcome"], "success")
            cur = conn.cursor.return_value.__enter__.return_value
            self.assertEqual([call.args[0] for call in cur.execute.call_args_list],
                             ["START TRANSACTION READ ONLY", "SELECT id FROM posts LIMIT 1"])
            conn.rollback.assert_called_once()
            connector.side_effect = OSError("synthetic-secret private-host")
            result = verify.mysql_probe(mysql_connect=connector, now=self.now)
            self.assertEqual(result["events"][0]["outcome"], "failure")
            self.assertNotIn("synthetic-secret", json.dumps(result))


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "requires disposable smoke PostgreSQL")
class VerificationSQL(unittest.TestCase):
    setUp = VerificationHTTP.setUp

    @classmethod
    def setUpClass(cls):
        cls.schema = "verification_" + uuid4().hex
        cls.dsn = os.environ["TEST_DATABASE_URL"]
        with psycopg.connect(cls.dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
        cls.env = patch.dict(os.environ, {"DATABASE_URL": make_conninfo(cls.dsn, options="-csearch_path=" + cls.schema)})
        cls.env.start()
        db.initialize()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        with psycopg.connect(cls.dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))

    def seed(self):
        source = uuid4()
        with db.connect() as conn:
            conn.execute("INSERT INTO newsletter_sources(id,title,url,article_mode) VALUES (%s,'Source','https://example.test',true)", (source,))
            job = conn.execute("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,
                captured_at,raw_content,image_policy,source_image) VALUES (%s,%s,'Source','https://example.test',
                %s,'text','source-first-v1',%s) RETURNING id""", (source, str(uuid4()), self.now, b"source")).fetchone()["id"]
            column = conn.execute("SELECT id FROM newsletter_columns LIMIT 1").fetchone()["id"]
            story = conn.execute("INSERT INTO newsletter_stories(job_id,column_id,headline,body) VALUES (%s,%s,'Title','Body') RETURNING id",
                                 (job, column)).fetchone()["id"]
            conn.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_id,ghost_status,status,
                delivered_at,image_completed,image_url) VALUES (%s,%s,%s,'draft','published',%s,true,%s)""",
                (story, uuid4(), self.post["id"], self.now, self.row["image_url"]))
            conn.execute("""INSERT INTO newsletter_digests(week_start,integration_id,status,selection_inputs)
                VALUES ('2026-10-18',%s,'delivered',%s)""", (uuid4(), Jsonb({"stories": [{"id": story}], "private": "not-for-api"})))
        return str(source), str(job)

    def test_projection_monotonicity_api_reads_and_no_business_writes(self):
        source, job = self.seed()
        self.post["feature_image_caption"] = "المصدر: Source"
        with db.connect() as conn:
            before = conn.execute("SELECT row_to_json(p) AS row FROM newsletter_publications p WHERE story_id=(SELECT id FROM newsletter_stories WHERE job_id=%s)", (job,)).fetchone()["row"]
        first = verify.ghost_probe(connect=db.connect, client=self.client, now=self.now, limit=10)
        verify.source_probe(connect=db.connect, client=self.client, now=self.now, limit=10)
        self.assertTrue(first["events"])
        self.assertEqual(first["events"][0]["references"]["job_id"], job)
        collector = "verification:job:" + job
        with db.connect() as conn:
            verify.save_verification(conn, collector, {"bad": True}, self.now - timedelta(seconds=1))
            verify.save_verification(conn, collector, {"bad": True}, self.now)
            result = api.read_monitoring(conn, "jobs", record_id=job, now=self.now)
            self.assertEqual(result["data"]["publication"]["intended_status"], "draft")
            self.assertEqual(result["data"]["ghost_verification"]["status"], "draft")
            self.assertEqual(result["data"]["image_verification"]["status"], "associated")
            self.assertEqual(len(result["data"]["branches"]["weekly"]["items"]), 1)
            self.assertNotIn("not-for-api", json.dumps(result))
            self.assertEqual(api.read_monitoring(conn, "sources", record_id=source, now=self.now)["data"]["cadence_seconds"], 7200)
        self.post["status"] = "published"
        self.post["feature_image_caption"] = "Caption<br>Credit"
        with db.connect() as conn:
            conn.execute("UPDATE newsletter_jobs SET image_policy='telegram-upload-v1',source_image=%s WHERE id=%s",
                         (b"saved-image", job))
            submission = conn.execute("""INSERT INTO newsletter_fast_track
                (bot_id,telegram_user_id,telegram_chat_id,message_id,original_url,normalized_url,job_id)
                VALUES (1,2,-3,826,'https://example.test','https://example.test',%s) RETURNING id""", (job,)).fetchone()["id"]
            conn.execute("""INSERT INTO newsletter_fast_track_images
                (job_id,source_submission_id,bot_id,telegram_chat_id,telegram_user_id,message_id,source_message_id,
                 image_sha256,image_mime,caption,credit,status)
                VALUES (%s,%s,1,-3,2,827,826,%s,'image/png','Caption','Credit','accepted')""",
                (job, submission, self.row["image_sha256"]))
        later = self.now + timedelta(seconds=30)
        verify.ghost_probe(connect=db.connect, client=self.client, now=later, limit=10)
        self.http_status = 500
        verify.ghost_probe(connect=db.connect, client=self.client, now=later + timedelta(seconds=30), limit=10)
        verify.source_probe(connect=db.connect, client=self.client, now=later + timedelta(seconds=30), limit=10)
        with db.connect() as conn:
            stored = conn.execute("SELECT * FROM newsletter_monitoring_state WHERE collector=%s", (collector,)).fetchone()
            self.assertEqual(stored["projection_version"], 3)
            with patch.object(httpx.Client, "request", side_effect=AssertionError("GET must use SQL only")):
                result = api.read_monitoring(conn, "jobs", record_id=job, now=later + timedelta(seconds=30))
            ghost = result["data"]["ghost_verification"]
            self.assertEqual(ghost["status"], "published")
            self.assertEqual(ghost["verified_at"], verify._stamp(later))
            self.assertEqual(ghost["freshness"], "stale")
            self.assertEqual(result["data"]["image_verification"]["receipt_association"], "verified")
            self.assertEqual(result["data"]["branches"]["image_receipts"]["items"][0]["source_message_id"], "826")
            source_result = api.read_monitoring(conn, "sources", record_id=source, now=later + timedelta(seconds=30))["data"]
            self.assertEqual(source_result["watch_verification"]["freshness"], "stale")
            self.assertEqual(source_result["observed_at"], verify._stamp(self.now))
            self.assertTrue(source_result["enabled"])
            after = conn.execute("SELECT row_to_json(p) AS row FROM newsletter_publications p WHERE story_id=(SELECT id FROM newsletter_stories WHERE job_id=%s)", (job,)).fetchone()["row"]
            self.assertEqual(before, after)


@unittest.skipUnless(os.getenv("TEST_MYSQL_HOST"), "requires disposable smoke MySQL")
class MySQLRead(unittest.TestCase):
    def test_actual_database_read_and_missing_table_failure(self):
        with patch.dict(os.environ, {"MONITORING_MYSQL_HOST": os.environ["TEST_MYSQL_HOST"],
                "MONITORING_MYSQL_USER": "root", "MONITORING_MYSQL_PASSWORD": "synthetic",
                "MONITORING_MYSQL_DATABASE": "ghost"}):
            self.assertEqual(verify.mysql_probe()["events"][0]["outcome"], "success")
            with patch.dict(os.environ, {"MONITORING_MYSQL_DATABASE": "information_schema"}):
                self.assertEqual(verify.mysql_probe()["events"][0]["outcome"], "failure")


if __name__ == "__main__":
    unittest.main()
