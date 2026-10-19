"""Exact generation-assessment delivery binding, real isolated smoke PostgreSQL.

Ghost uses synthetic HTTP transport; no worker or provider calls are needed.
"""

import json
import os
import unittest
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from newsletter import publication as p, source_assessment as a
from newsletter.db import connect, initialize
from newsletter.digest import local_today
from test_source_assessment import preferences, result


REAL_CLIENT = httpx.Client


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class SourcePublicationTests(unittest.TestCase):
    def setUp(self):
        self.schema = "source_publication_" + uuid4().hex
        env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PGOPTIONS": "-c search_path=" + self.schema,
            "GHOST_PUBLISHING_ENABLED": "true", "GHOST_API_URL": "http://ghost:2368",
            "GHOST_PUBLIC_URL": "https://news.test", "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64,
            "ASSESSMENT_ENABLED": "true", "TYPESAFE_MODEL": "jev-1.13.0",
            "SOURCE_MAX_AGE_DAYS": "7", "EPINEWS_TIMEZONE": "Asia/Riyadh",
        })
        env.start()
        self.addCleanup(env.stop)
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        initialize()
        self.posts = {}
        self.calls = []
        self.timeout_after = False
        for name in ("relevance_configuration", "check_relevance", "compact_assessment_tags"):
            guard = patch.object(p, name, side_effect=AssertionError("Legacy gate called: " + name))
            guard.start()
            self.addCleanup(guard.stop)
        client = patch.object(p.httpx, "Client", side_effect=lambda **kw: REAL_CLIENT(
            transport=httpx.MockTransport(self.respond), **kw))
        client.start()
        self.addCleanup(client.stop)

    def drop_schema(self):
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def respond(self, request):
        self.calls.append(request)
        self.assertEqual(request.url.host, "ghost")
        if request.method == "GET":
            slug = request.url.params["filter"].removeprefix("tag:")
            posts = [post for post in self.posts.values() if any(t["slug"] == slug for t in post["tags"])]
            return httpx.Response(200, json={"posts": posts})
        self.assertEqual(request.method, "POST", "Initial delivery must never update a Ghost post")
        data = json.loads(request.content)["posts"][0]
        post = {**data, "id": uuid4().hex[:24], "url": "https://news.test/article/",
                "updated_at": "2026-10-19T01:00:00.000Z"}
        post["tags"] = [{"id": uuid4().hex[:24], "slug": t.get("slug", "topic"), **t,
                         "visibility": "internal" if t["name"].startswith("#") else "public"}
                        for t in data["tags"]]
        self.posts[post["id"]] = post
        if self.timeout_after:
            raise httpx.ReadTimeout("lost response", request=request)
        return httpx.Response(201, json={"posts": [post]})

    def fixture(self, *, intent="draft", legacy=False, fast=False, bind=True, complete=True, **answers):
        with connect() as db:
            if not legacy:
                a.activate(db)
            source = None if fast else uuid4()
            if source:
                db.execute("INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'Source','https://source.test')", (source,))
            job = db.execute("""INSERT INTO newsletter_jobs
                (source_id,snapshot_id,source_title,source_url,captured_at,raw_content,source_published_at,image_policy)
                VALUES (%s,%s,'Routine health report','https://source.test/article',clock_timestamp(),
                    'Saved routine public health surveillance',%s,'source-first-v1') RETURNING *""",
                (source, str(uuid4()), local_today())).fetchone()
            if fast:
                db.execute("""INSERT INTO newsletter_fast_track
                    (bot_id,telegram_user_id,telegram_chat_id,message_id,original_url,normalized_url,job_id)
                    VALUES (1,2,-3,4,'https://source.test/article','https://source.test/article',%s)""", (job["id"],))
            current = None
            if not legacy and not fast:
                with patch.object(a, "preference_context", return_value=preferences(True)):
                    current = a.ensure_assessment(db, job)
                if complete:
                    self.complete(db, current, **answers)
            column = db.execute("SELECT min(id) AS id FROM newsletter_columns").fetchone()["id"]
            story = db.execute("""INSERT INTO newsletter_stories
                (job_id,column_id,headline,body,source_assessment_id) VALUES (%s,%s,'Brief','First.\n\nSecond.',%s)
                RETURNING *""", (job["id"], column, current["id"] if current and bind else None)).fetchone()
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,ghost_only)
                VALUES (%s,%s,%s,%s)""", (story["id"], uuid4(), intent, intent == "draft"))
            return story, current

    def complete(self, db, current, **answers):
        validated = a.validate_result(result(**answers), current["model"], current["preferences"])
        db.execute("""UPDATE newsletter_source_assessments SET status=%s,eligible=%s,result=%s,
            completed_at=clock_timestamp() WHERE id=%s""",
            ("inconclusive" if validated["outcome"] == "inconclusive" else "complete",
             validated["eligible"], Jsonb(validated), current["id"]))

    def row(self, story):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone()

    def deliver(self, story):
        self.assertTrue(p.process_publication(story["id"]))
        return self.row(story)

    def due(self, story):
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET status='pending',available_at=now() WHERE story_id=%s", (story["id"],))

    def assert_held(self, story):
        with patch.object(p, "prepare_image", return_value=True) as prepare:
            row = self.deliver(story)
        prepare.assert_not_called()
        self.assertIn(row["status"], ("failed", "blocked"))
        self.assertFalse(row["mutation_pending"])
        self.assertIsNone(row["assessment_hold_id"], "Source IDs must never enter legacy holds")
        self.assertIsNone(row["assessment_hold_reason"])
        self.assertFalse(any(r.method == "POST" for r in self.calls))
        return row

    def test_exact_eligible_binding_all_intents_health_tags_and_announcements(self):
        for intent in ("draft", "published"):
            with self.subTest(intent=intent):
                story, current = self.fixture(intent=intent)
                row = self.deliver(story)
                self.assertEqual(row["status"], "published")
                post = self.posts[row["ghost_id"]]
                self.assertEqual(post["status"], intent)
                self.assertEqual(row["assessment_tags"], ["jev-original-source-source-editorial-v1",
                    "jev-original-source-health-public-health", "jev-original-source-confidence-0-70"])
                self.assertTrue(all("significance" not in t["slug"] for t in post["tags"]))
                with connect() as db:
                    self.assertEqual(db.execute("SELECT source_assessment_id FROM newsletter_stories WHERE id=%s",
                        (story["id"],)).fetchone()["source_assessment_id"], current["id"])
                    count = db.execute("SELECT count(*) AS n FROM newsletter_telegram_announcements WHERE story_id=%s",
                        (story["id"],)).fetchone()["n"]
                    self.assertEqual(count, int(intent == "draft"))

    def test_unbound_story_and_cross_job_binding_cannot_deliver(self):
        for intent in ("draft", "published"):
            story, _ = self.fixture(intent=intent, bind=False)
            self.assert_held(story)
        _, other_assessment = self.fixture()
        story, _ = self.fixture()
        with connect() as db:
            db.execute("UPDATE newsletter_stories SET source_assessment_id=%s WHERE id=%s",
                       (other_assessment["id"], story["id"]))
        self.assert_held(story)

    def test_pending_disabled_rejected_withheld_uncertain_and_invalid_result_hold(self):
        cases = ({"complete": False}, {"health": "not_public_health", "confidence": .85},
                 {"preference": "downrank", "preference_confidence": .7}, {"confidence": .69}, {})
        for intent in ("draft", "published"):
            for answers in cases:
                with self.subTest(intent=intent, answers=answers):
                    story, _ = self.fixture(intent=intent, **answers)
                    env = {"ASSESSMENT_ENABLED": "false"} if not answers else {}
                    with patch.dict(os.environ, env):
                        self.assert_held(story)
        story, current = self.fixture()
        with connect() as db:
            broken = result(confidence=None)
            db.execute("UPDATE newsletter_source_assessments SET result=%s WHERE id=%s", (Jsonb(broken), current["id"]))
        self.assert_held(story)

    def test_latest_eligible_reassessment_never_authorizes_previous_brief(self):
        story, original = self.fixture()
        with connect() as db:
            latest = a.reassess(db, story["job_id"], uuid4())
            self.complete(db, latest)
            self.assertTrue(a.status(db, story["job_id"])["eligible"])
            self.assertNotEqual(latest["id"], original["id"])
        self.assert_held(story)

    def test_capture_and_model_drift_hold_before_images(self):
        story, _ = self.fixture()
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET raw_content='Changed capture' WHERE id=%s", (story["job_id"],))
        self.assert_held(story)
        story, _ = self.fixture()
        with patch.dict(os.environ, {"TYPESAFE_MODEL": "jev-1.14.0"}):
            self.assert_held(story)

    def test_recheck_under_write_barrier_after_expensive_work(self):
        for change in ("reassessment", "capture", "binding", "disabled", "freshness"):
            with self.subTest(change=change):
                story, _ = self.fixture()
                self.calls.clear()
                def during_image(*args):
                    with connect() as db:
                        if change == "reassessment":
                            latest = a.reassess(db, story["job_id"], uuid4())
                            self.complete(db, latest)
                        elif change == "capture":
                            db.execute("UPDATE newsletter_jobs SET raw_content='Changed' WHERE id=%s", (story["job_id"],))
                        elif change == "binding":
                            db.execute("UPDATE newsletter_stories SET source_assessment_id=NULL WHERE id=%s", (story["id"],))
                        elif change == "freshness":
                            db.execute("UPDATE newsletter_jobs SET source_published_at=%s WHERE id=%s",
                                       (local_today() - timedelta(days=8), story["job_id"]))
                        else:
                            os.environ["ASSESSMENT_ENABLED"] = "false"
                    return True
                with patch.dict(os.environ), patch.object(p, "prepare_image", side_effect=during_image) as prepare:
                    row = self.deliver(story)
                prepare.assert_called_once()
                self.assertIn(row["status"], ("failed", "blocked"))
                self.assertFalse(row["mutation_pending"])
                self.assertIsNone(row["assessment_hold_id"])
                self.assertFalse(any(r.method == "POST" for r in self.calls))

    def test_legacy_undelivered_after_cutover_held_without_classifier(self):
        draft, _ = self.fixture(legacy=True)
        published, _ = self.fixture(legacy=True, intent="published")
        with connect() as db:
            a.activate(db)
        for story in (draft, published):
            row = self.assert_held(story)
            self.assertEqual(row["status"], "blocked")
            self.assertEqual(row["attempts"], 0)
            self.assertIn("transition not authorized", row["error"])

    def test_legacy_cutover_during_images_rechecked_at_barrier(self):
        story, _ = self.fixture(legacy=True, intent="published")
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET relevance=.95,relevance_version='positive-health-v1' WHERE id=%s", (story["job_id"],))
        def activate(*args):
            with connect() as db:
                a.activate(db)
            return True
        with patch.object(p, "relevance_configuration", return_value={}), patch.object(p, "prepare_image", side_effect=activate):
            row = self.deliver(story)
        self.assertEqual(row["status"], "blocked")
        self.assertFalse(row["mutation_pending"])
        self.assertFalse(any(r.method == "POST" for r in self.calls))

    def test_fast_track_bypasses_assessment_even_after_cutover(self):
        story, _ = self.fixture(fast=True, intent="published")
        with patch.dict(os.environ, {"ASSESSMENT_ENABLED": "false"}), patch.object(a, "status", side_effect=AssertionError("Fast-track assessed")):
            row = self.deliver(story)
        self.assertEqual(row["status"], "published")
        self.assertIsNone(row["assessment_tags"])

    def test_delivered_discovered_and_uncertain_identities_reconcile_before_gate(self):
        fixtures = []
        for legacy in (True, False):
            for kind in ("delivered", "discovered", "uncertain"):
                story, _ = self.fixture(legacy=legacy, intent="published")
                fixtures.append((legacy, kind, story))
        for legacy, kind, story in fixtures:
            with self.subTest(legacy=legacy, kind=kind):
                # Seed a remote identity through the transport, not the gated function.
                row = self.row(story)
                row["sent_revision"] = 1
                with REAL_CLIENT(transport=httpx.MockTransport(self.respond)) as client:
                    p.request(client, "POST", "", json={"posts": [{"title": "Editor title", "html": "Editor text",
                        "status": "published", "tags": [{"name": "#" + slug, "slug": slug}
                        for slug in (p.identity_tag(row), p.revision_tag(row))]}]})
                post = list(self.posts.values())[-1]
                with connect() as db:
                    if kind == "delivered":
                        db.execute("UPDATE newsletter_publications SET ghost_id=%s,delivered_at=now(),published_revision=1 WHERE story_id=%s",
                                   (post["id"], story["id"]))
                    elif kind == "uncertain":
                        db.execute("UPDATE newsletter_publications SET mutation_pending=true,sent_revision=1 WHERE story_id=%s", (story["id"],))
                self.calls.clear()
                with patch.object(a, "status", side_effect=AssertionError("Identity gated")), patch.dict(os.environ, {"ASSESSMENT_ENABLED": "false"}):
                    self.assertEqual(self.deliver(story)["status"], "published")
                self.assertEqual([r.method for r in self.calls], ["GET"])
                self.assertEqual(post["title"], "Editor title")

    def test_lost_create_response_reconciles_once_despite_disabled_assessment(self):
        story, _ = self.fixture()
        self.timeout_after = True
        row = self.deliver(story)
        self.assertTrue(row["mutation_pending"])
        self.assertEqual(len(self.posts), 1)
        self.due(story)
        with patch.dict(os.environ, {"ASSESSMENT_ENABLED": "false"}):
            self.assertEqual(self.deliver(story)["status"], "published")
        self.assertEqual(sum(r.method == "POST" for r in self.calls), 1)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_telegram_announcements").fetchone()["n"], 1)

    def test_uncertain_absent_and_deleted_delivered_never_recreate(self):
        for delivered in (False, True):
            story, _ = self.fixture(bind=False)
            with connect() as db:
                if delivered:
                    db.execute("UPDATE newsletter_publications SET ghost_id=%s,delivered_at=now(),published_revision=1 WHERE story_id=%s",
                               (uuid4().hex[:24], story["id"]))
                else:
                    db.execute("UPDATE newsletter_publications SET mutation_pending=true,sent_revision=1 WHERE story_id=%s", (story["id"],))
            self.calls.clear()
            with patch.object(a, "status", side_effect=AssertionError("Identity gated")):
                row = self.deliver(story)
            self.assertEqual(row["status"], "failed" if delivered else "blocked")
            self.assertEqual([r.method for r in self.calls], ["GET"])
            self.assertEqual(row["mutation_pending"], not delivered)

    def test_schema_binding_fk_idempotence_and_reconnect(self):
        story, current = self.fixture()
        initialize()
        with connect() as db:
            self.assertEqual(db.execute("SELECT source_assessment_id FROM newsletter_stories WHERE id=%s",
                (story["id"],)).fetchone()["source_assessment_id"], current["id"])
            with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                db.execute("UPDATE newsletter_stories SET source_assessment_id=-1 WHERE id=%s", (story["id"],))
