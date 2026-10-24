"""Actual publication SQL -> normalized observations -> SQLite monitor; Ghost is synthetic."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql

from newsletter import db, monitor, monitoring_events, publication


REAL_CLIENT = httpx.Client


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Requires isolated smoke PostgreSQL")
class PublicationMonitoringTests(unittest.TestCase):
    def setUp(self):
        self.schema = "monitoring_publication_" + uuid4().hex
        self.admin = psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True)
        self.admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.cleanup_schema)
        env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PGOPTIONS": "-c search_path=" + self.schema,
            "GHOST_PUBLISHING_ENABLED": "false", "ASSESSMENT_ENABLED": "false",
            "GHOST_API_URL": "http://ghost:2368", "GHOST_PUBLIC_URL": "https://news.test",
            "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64,
            "APP_TOKEN": "", "EPINEWS_REQUIRE_AUTH": "false", "EPINEWS_GHOST_ONLY": "false",
            "MONITORING_TELEGRAM_ENABLED": "true",
        })
        env.start()
        self.addCleanup(env.stop)
        # The dedicated monitoring connection supplies its own libpq options.
        # Keep every observation in this test's schema, including separate reads.
        monitoring_connection = patch.object(monitoring_events, "connect", db.connect)
        monitoring_connection.start()
        self.addCleanup(monitoring_connection.stop)
        db.initialize()
        os.environ["GHOST_PUBLISHING_ENABLED"] = "true"
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        with self.conn.transaction():
            self.cursor = monitoring_events.read_canonical(self.conn, cursor=None, limit=100)["next_cursor"]
        source = uuid4()
        self.conn.execute("INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'Source','https://source.test')", (source,))
        self.job = self.conn.execute("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,
            source_url,captured_at,raw_content,source_published_at,status,image_policy,relevance,relevance_version)
            VALUES (%s,'1','Source','https://source.test',now(),'Saved source',%s,'complete',
                'source-first-v1',0.95,%s) RETURNING id""",
            (source, datetime.now(timezone.utc).date(), publication.RELEVANCE_VERSION)).fetchone()["id"]
        self.story = self.conn.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body)
            SELECT %s,min(id),'Headline','Body' FROM newsletter_columns RETURNING id""", (self.job,)).fetchone()["id"]
        self.integration = uuid4()
        self.conn.execute("INSERT INTO newsletter_publications(story_id,integration_id) VALUES (%s,%s)",
                          (self.story, self.integration))
        self.remote = None
        self.mode = "timeout-after"
        self.calls = []
        self.on_write = None
        clients = patch.object(publication.httpx, "Client", side_effect=lambda **kw:
                               REAL_CLIENT(transport=httpx.MockTransport(self.respond), **kw))
        clients.start()
        self.addCleanup(clients.stop)
        classifier = patch.object(publication, "relevance_configuration", return_value={})
        classifier.start()
        self.addCleanup(classifier.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.spool = monitor.open_spool(directory.name + "/monitor.sqlite3")
        self.addCleanup(self.spool.close)

    def cleanup_schema(self):
        self.admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))
        self.admin.close()

    def respond(self, request):
        self.calls.append(request.method)
        if request.method == "GET":
            if self.mode == "lookup-rejected":
                return httpx.Response(401)
            return httpx.Response(200, headers={"Date": "Fri, 23 Oct 2026 12:00:00 GMT"},
                                  json={"posts": [self.remote] if self.remote else []})
        if self.on_write:
            self.on_write()
        if self.mode == "rejected":
            return httpx.Response(401)
        if self.mode == "timeout-before":
            raise httpx.ReadTimeout("synthetic lost response", request=request)
        payload = json.loads(request.content)["posts"][0]
        if request.method == "POST":
            self.assertIsNone(self.remote, "Never recreate an existing identity")
            self.remote = {**payload, "id": "c" * 24, "url": "https://news.test/article/",
                           "updated_at": "2026-10-22T00:00:00Z"}
            self.remote["tags"] = [{**tag, "id": uuid4().hex[:24], "slug": tag.get("slug", "topic"),
                                    "visibility": "internal" if tag["name"].startswith("#") else "public"}
                                   for tag in payload["tags"]]
        else:
            self.assertEqual(request.method, "PUT")
            self.remote.update(payload)
        if self.mode == "timeout-after":
            raise httpx.ReadTimeout("synthetic lost response", request=request)
        return httpx.Response(200, json={"posts": [self.remote]})

    def row(self):
        return self.conn.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (self.story,)).fetchone()

    def due(self):
        self.conn.execute("UPDATE newsletter_publications SET available_at=now() WHERE story_id=%s", (self.story,))

    def observations(self):
        return [r["envelope"] for r in self.conn.execute(
            "SELECT envelope FROM newsletter_monitoring_events ORDER BY occurred_at,event_id").fetchall()]

    def collect(self):
        with self.conn.transaction():
            page = monitoring_events.read_canonical(self.conn, cursor=self.cursor, limit=100)
        self.assertEqual(page["coverage"]["missing_components"], [])
        self.cursor = page["next_cursor"]
        events = page["events"] + self.observations()
        for event in events:
            self.assertIn(monitor.accept_event(self.spool, event), ("stored", "duplicate"))
        monitor.collect_once(self.spool, now=datetime.now(timezone.utc), probes={}, canonical_reader=None)
        return events

    def records(self, kind):
        return [json.loads(row[0]) for row in self.spool.execute("SELECT payload FROM projections WHERE kind=?", (kind,))]

    def recover(self, incident):
        sent = []
        monitor.send_alerts_once(self.spool, now=datetime.now(timezone.utc),
                          send=lambda text, identity: sent.append(identity) or {"outcome": "sent", "message_id": 1})
        before = list(self.calls)
        saved = self.conn.execute("SELECT to_jsonb(p) AS row FROM newsletter_publications p").fetchall()
        weekly = self.conn.execute("SELECT to_jsonb(d) AS row FROM newsletter_digests d").fetchall()
        work = monitor._recovery_check(self.spool, db.connect)
        call = next(work)
        with self.assertRaises(StopIteration):
            work.send(call())
        recovered = next(i for i in self.records("incidents") if i["incident_id"] == incident["incident_id"])
        self.assertEqual(recovered["lifecycle"], "recovered")
        self.assertFalse(recovered["uncertain"])
        self.assertEqual(self.calls, before + ["GET"])
        self.assertEqual(self.conn.execute("SELECT to_jsonb(p) AS row FROM newsletter_publications p").fetchall(), saved)
        self.assertEqual(self.conn.execute("SELECT to_jsonb(d) AS row FROM newsletter_digests d").fetchall(), weekly)
        alerts = [a for a in self.records("alerts") if a["incident_id"] == incident["incident_id"]]
        self.assertEqual({a["transition"] for a in alerts}, {"open", "recovered"})
        monitor.send_alerts_once(self.spool, now=datetime.now(timezone.utc),
                          send=lambda text, identity: sent.append(identity) or {"outcome": "sent", "message_id": 2})
        self.assertEqual(len(sent), 2)

    def test_ambiguous_create_immediately_qualifies_and_exact_readback_reconciles(self):
        publication.process_publication(self.story)
        failed = self.row()
        self.assertEqual(failed["status"], "failed")
        self.assertTrue(failed["mutation_pending"])
        events = self.collect()
        uncertain = next(e for e in events if e["component"] == "publication" and e["outcome"] == "uncertain")
        write = self.conn.execute("SELECT id FROM newsletter_events WHERE event='publication_write_started'").fetchone()
        self.assertEqual(uncertain["operation_id"], "publication-write:" + str(write["id"]))
        self.assertEqual(uncertain["references"]["revision"], "1")
        incident = next(i for i in self.records("incidents") if i["uncertain"])
        self.assertIsNotNone(incident["qualified_at"])
        self.assertEqual(len(self.records("alerts")), 1)
        self.mode = "ok"
        self.due()
        publication.process_publication(self.story)
        confirmed = next(e for e in self.collect() if e["code"] == "operation_reconciled")
        self.assertEqual(confirmed["operation_id"], uncertain["operation_id"])
        self.assertNotEqual(confirmed["attempt_id"], uncertain["attempt_id"])
        self.assertEqual(self.calls, ["GET", "POST", "GET"])
        self.assertEqual(self.row()["status"], "published")
        self.assertFalse(self.row()["mutation_pending"])
        incident = next(i for i in self.records("incidents") if i["incident_id"] == incident["incident_id"])
        self.assertFalse(incident["uncertain"])
        # One verified observation is not the monitor's two-success recovery policy.
        self.assertEqual(incident["lifecycle"], "active")
        self.recover(incident)

    def test_absent_readback_keeps_original_uncertainty_without_resend(self):
        self.mode = "timeout-before"
        publication.process_publication(self.story)
        original = next(e for e in self.collect() if e["outcome"] == "uncertain")
        self.mode = "ok"
        self.due()
        publication.process_publication(self.story)
        events = self.collect()
        self.assertEqual(self.row()["status"], "blocked")
        self.assertTrue(self.row()["mutation_pending"])
        self.assertFalse(any(e["code"] == "operation_reconciled" for e in events))
        self.assertTrue(all(e["operation_id"] == original["operation_id"] for e in self.observations()
                            if e["outcome"] == "uncertain"))
        self.assertEqual(self.calls, ["GET", "POST", "GET"])

    def test_canonical_unconfirmed_readback_uses_original_write_identity(self):
        self.mode = "timeout-before"
        publication.process_publication(self.story)
        original = next(e for e in self.collect() if e["outcome"] == "uncertain")
        self.mode = "ok"
        self.due()
        publication.process_publication(self.story)
        blocked = next(e for e in self.collect() if e["event_id"].endswith(":publication_blocked"))
        self.assertEqual(blocked["outcome"], "uncertain")
        self.assertEqual(blocked["operation_id"], original["operation_id"])
        self.assertEqual(blocked["code"], original["code"])
        self.assertEqual(len(self.records("alerts")), 1)

    def test_definitive_rejection_is_failure_and_next_write_has_new_identity(self):
        self.mode = "rejected"
        publication.process_publication(self.story)
        self.assertFalse(self.row()["mutation_pending"])
        first = self.collect()
        self.assertFalse(any(e["outcome"] == "uncertain" for e in first))
        self.assertTrue(any(e["outcome"] == "failure" for e in first))
        self.assertEqual(self.records("alerts"), [])
        rejected = next(e for e in self.observations() if e["code"] == "ghost_write_rejected")
        self.mode = "timeout-after"
        self.due()
        publication.process_publication(self.story)
        uncertain = next(e for e in self.collect() if e["outcome"] == "uncertain")
        self.assertNotEqual(rejected["operation_id"], uncertain["operation_id"])
        self.assertFalse(any(e["code"] == "operation_reconciled" for e in self.observations()))

    def test_lost_claim_does_not_emit_fenced_failure(self):
        self.on_write = lambda: self.conn.execute("""UPDATE newsletter_publications
            SET claim_token=%s WHERE story_id=%s""", (uuid4(), self.story))
        publication.process_publication(self.story)
        self.assertEqual(self.row()["status"], "processing")
        self.assertTrue(self.row()["mutation_pending"])
        self.assertFalse(any(e["outcome"] in ("failure", "uncertain") for e in self.collect()))

    def test_failure_observation_rolls_back_with_fenced_transition(self):
        original = publication.observe_write
        def rollback(*args):
            original(*args)
            raise RuntimeError("synthetic failure transaction rollback")
        with patch.object(publication, "observe_write", side_effect=rollback), self.assertRaises(RuntimeError):
            publication.process_publication(self.story)
        self.assertEqual(self.row()["status"], "processing")
        self.assertTrue(self.row()["mutation_pending"])
        self.assertFalse(any(e["outcome"] in ("failure", "uncertain") for e in self.collect()))

    def test_definitive_lookup_rejection_does_not_disprove_original_write(self):
        publication.process_publication(self.story)
        original = next(e for e in self.collect() if e["outcome"] == "uncertain")
        self.mode = "lookup-rejected"
        self.due()
        publication.process_publication(self.story)
        latest = self.observations()[-1]
        self.assertEqual(latest["outcome"], "uncertain")
        self.assertEqual(latest["operation_id"], original["operation_id"])
        self.assertTrue(self.row()["mutation_pending"])
        self.assertEqual(self.calls, ["GET", "POST", "GET"])

    def test_identity_handoff_without_sent_revision_is_not_reconciliation(self):
        publication.process_publication(self.story)
        self.collect()
        self.conn.execute("""UPDATE newsletter_publications SET ghost_id=%s,delivered_at=now(),
            published_revision=1 WHERE story_id=%s""", (self.remote["id"], self.story))
        self.remote["tags"] = [tag for tag in self.remote["tags"] if not tag["slug"].endswith("-r1")]
        self.mode = "ok"
        self.due()
        publication.process_publication(self.story)
        self.assertFalse(any(e["code"] == "operation_reconciled" for e in self.collect()))
        detail = self.conn.execute("""SELECT detail FROM newsletter_events WHERE event='publication_published'
            ORDER BY id DESC LIMIT 1""").fetchone()["detail"]
        self.assertIsNone(detail)
        self.assertTrue(next(i for i in self.records("incidents") if i["code"] == "ghost_write_unconfirmed")["uncertain"])

    def prepare_image_put(self):
        self.mode = "ok"
        publication.process_publication(self.story)
        self.conn.execute("""UPDATE newsletter_publications SET generated_image=%s,image_mime='image/png',
            image_url='https://news.test/content/images/saved.png' WHERE story_id=%s""", (b"saved image", self.story))
        self.calls.clear()

    def test_ambiguous_image_put_qualifies_and_same_target_readback_reconciles(self):
        self.prepare_image_put()
        self.mode = "timeout-after"
        publication.process_published_image(self.story)
        self.assertTrue(self.row()["image_mutation_pending"])
        self.assertFalse(self.row()["image_completed"])
        original = next(e for e in self.collect() if e["component"] == "image" and e["outcome"] == "uncertain")
        self.assertTrue(original["operation_id"].startswith("image-write:" + self.remote["id"] + ":"))
        incident = next(i for i in self.records("incidents") if i["component"] == "image")
        self.assertIsNotNone(incident["qualified_at"])
        self.mode = "ok"
        publication.process_published_image(self.story)
        reconciled = next(e for e in self.collect() if e["component"] == "image" and e["code"] == "operation_reconciled")
        self.assertEqual(reconciled["operation_id"], original["operation_id"])
        self.assertEqual(self.calls, ["GET", "GET", "PUT", "GET"])
        self.assertTrue(self.row()["image_completed"])
        self.assertFalse(next(i for i in self.records("incidents") if i["incident_id"] == incident["incident_id"])["uncertain"])
        self.recover(incident)

    def test_absent_image_readback_never_claims_reconciliation_or_resends(self):
        self.prepare_image_put()
        self.mode = "timeout-before"
        publication.process_published_image(self.story)
        original = next(e for e in self.collect() if e["component"] == "image" and e["outcome"] == "uncertain")
        self.mode = "ok"
        publication.process_published_image(self.story)
        events = self.collect()
        self.assertFalse(any(e["code"] == "operation_reconciled" for e in events))
        self.assertEqual(self.calls, ["GET", "GET", "PUT", "GET"])
        self.assertTrue(self.row()["image_completed"])
        self.assertTrue(all(e["operation_id"] == original["operation_id"] for e in self.observations()
                            if e["component"] == "image" and e["outcome"] == "uncertain"))

    def test_definitive_image_put_rejection_is_failure_not_uncertainty(self):
        self.prepare_image_put()
        self.mode = "rejected"
        publication.process_published_image(self.story)
        events = self.collect()
        rejected = next(e for e in events if e["component"] == "image" and e["code"] == "image_write_rejected")
        self.assertEqual(rejected["outcome"], "failure")
        self.assertFalse(any(e["outcome"] == "uncertain" for e in events))
        self.assertEqual(self.records("alerts"), [])
        self.assertTrue(self.row()["image_mutation_pending"])
        self.assertFalse(self.row()["image_completed"])

    def test_acknowledged_new_create_is_not_reconciliation(self):
        self.mode = "ok"
        publication.process_publication(self.story)
        events = self.collect()
        self.assertTrue(any(e["code"] == "ghost_write_acknowledged" for e in events))
        self.assertFalse(any(e["code"] == "operation_reconciled" for e in events))
        self.assertEqual(self.records("alerts"), [])

    def test_stale_source_exclusion_is_expected_not_alertable(self):
        self.conn.execute("UPDATE newsletter_jobs SET source_published_at=%s WHERE id=%s",
                          (datetime.now(timezone.utc).date() - timedelta(days=30), self.job))
        publication.process_publication(self.story)
        self.assertEqual(self.row()["status"], "blocked")
        self.assertFalse(self.row()["mutation_pending"])
        event = next(e for e in self.collect() if e["code"] == "source_freshness")
        self.assertEqual(event["outcome"], "expected")
        self.assertEqual(self.records("incidents"), [])
        self.assertEqual(self.calls, ["GET"])


if __name__ == "__main__":
    unittest.main()
