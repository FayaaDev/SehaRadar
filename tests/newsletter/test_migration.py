"""Pure eligibility checks and optional isolated PostgreSQL migration checks."""

from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from newsletter import migration
from newsletter.operator import OperatorError


class EligibilityTests(unittest.TestCase):
    def test_exact_exclusions(self):
        now = datetime.now(timezone.utc)
        row = {"review_status": "pending", "delivered_at": None, "ghost_id": None,
               "published_revision": 0, "publication_status": None, "publication_activated_at": now - timedelta(days=1),
               "created_at": now, "job_status": "complete", "captured_at": now, "integration_id": None,
               "ghost_status": None, "mutation_pending": False, "sent_revision": None}
        self.assertIsNone(migration.exclusion(row, now))
        for changes, expected in (
            ({"review_status": "rejected"}, "rejected"),
            ({"review_status": "approved"}, "not_pending"),
            ({"delivered_at": now}, "already_handed_off"),
            ({"ghost_id": "managed"}, "already_handed_off"),
            ({"published_revision": 1}, "already_handed_off"),
            ({"publication_activated_at": None}, "outside_activation"),
            ({"created_at": now - timedelta(days=2)}, "outside_activation"),
            ({"created_at": now + timedelta(seconds=1)}, "after_inventory_cutoff"),
            ({"captured_at": None}, "capture_or_generation_incomplete"),
            ({"job_status": "failed"}, "capture_or_generation_incomplete"),
            ({"integration_id": uuid4(), "ghost_status": "published"}, "public_intent"),
            ({"mutation_pending": True}, "uncertain_write_reconcile_first"),
            ({"publication_status": "blocked"}, "uncertain_write_reconcile_first"),
            ({"publication_status": "processing"}, "processing"),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(migration.exclusion({**row, **changes}, now), expected)
        self.assertIsNone(migration.exclusion({**row, "integration_id": uuid4(), "ghost_status": "draft",
                                             "publication_status": "failed", "sent_revision": 1}, now))
        self.assertEqual(migration.json_value({"cutoff": now})["cutoff"], now.isoformat())


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "requires isolated TEST_DATABASE_URL")
class MigrationDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from newsletter.db import initialize
        cls.psycopg, cls.sql = psycopg, sql
        cls.url = os.environ["TEST_DATABASE_URL"]
        cls.schema = "migration_test_" + uuid4().hex
        with psycopg.connect(cls.url, autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
        cls.env = patch.dict(os.environ, {"DATABASE_URL": make_conninfo(cls.url, options=f"-csearch_path={cls.schema}"),
                            "GHOST_PUBLISHING_ENABLED": "false", "ASSESSMENT_ENABLED": "false"})
        cls.env.start()
        try:
            initialize()
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        with cls.psycopg.connect(cls.url, autocommit=True) as db:
            db.execute(cls.sql.SQL("DROP SCHEMA {} CASCADE").format(cls.sql.Identifier(cls.schema)))

    def setUp(self):
        from newsletter.db import connect
        self.db = connect()
        self.addCleanup(self.db.close)
        if self.db.execute("SELECT to_regclass('newsletter_migration_runs') AS name").fetchone()["name"]:
            self.db.execute("DELETE FROM newsletter_migration_runs")
        self.db.execute("TRUNCATE newsletter_sources,newsletter_jobs,newsletter_stories CASCADE")
        self.db.execute("UPDATE newsletter_state SET publication_activated_at=now()-interval '1 day' WHERE id=1")
        self.source = uuid4()
        self.db.execute("INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'Test','https://agency.test')", (self.source,))
        self.topic = self.db.execute("SELECT id FROM newsletter_columns ORDER BY id LIMIT 1").fetchone()["id"]

    def story(self, **changes):
        from newsletter.digest import local_today
        job = self.db.execute("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,
            captured_at,raw_content,status,source_published_at)
            VALUES (%s,%s,'Test','https://agency.test/article',now(),'Saved evidence','complete',%s)
            RETURNING id""", (self.source, str(uuid4()), local_today())).fetchone()["id"]
        story = self.db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body,review_status)
            VALUES (%s,%s,'Original','Saved snapshot','pending') RETURNING id""", (job, self.topic)).fetchone()["id"]
        for key, value in changes.items():
            self.db.execute(self.sql.SQL("UPDATE newsletter_stories SET {}=%s WHERE id=%s").format(self.sql.Identifier(key)),
                            (value, story))
        return story

    def publication(self, story_id, **changes):
        self.db.execute("INSERT INTO newsletter_publications(story_id,integration_id,ghost_status) VALUES (%s,%s,'draft')",
                        (story_id, uuid4()))
        for key, value in changes.items():
            self.db.execute(self.sql.SQL("UPDATE newsletter_publications SET {}=%s WHERE story_id=%s").format(self.sql.Identifier(key)),
                            (value, story_id))

    def test_inventory_and_immutable_approved_set(self):
        selected, unrelated = self.story(), self.story()
        rejected = self.story(review_status="rejected")
        public, ambiguous = self.story(), self.story()
        self.publication(public, ghost_status="published")
        self.publication(ambiguous, mutation_pending=True, sent_revision=1, status="blocked")
        with self.db.transaction():
            self.db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            report = migration.inventory(self.db)
        self.assertEqual(report["eligible_ids"], [selected, unrelated])
        self.assertEqual({row["id"]: row["exclusion"] for row in report["items"] if row["exclusion"]},
                         {rejected: "rejected", public: "public_intent", ambiguous: "uncertain_write_reconcile_first"})
        run_id = uuid4()
        saved = migration.prepare(self.db, run_id, [selected])
        self.assertEqual(saved["story_ids"], [selected])
        self.assertEqual(migration.prepare(self.db, run_id, [selected])["inventory"], saved["inventory"])
        with self.assertRaises(OperatorError):
            migration.prepare(self.db, run_id, [selected, unrelated])
        for ids in ([rejected], [public], [ambiguous], [99999999]):
            with self.assertRaises(OperatorError):
                migration.prepare(self.db, uuid4(), ids)
        self.assertIsNone(self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (selected,)).fetchone())

    def test_exact_scope_resume_crash_and_no_snapshot_changes(self):
        selected, unrelated = self.story(), self.story()
        self.publication(unrelated)
        original = self.db.execute("SELECT * FROM newsletter_stories WHERE id=%s", (selected,)).fetchone()
        unrelated_before = self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (unrelated,)).fetchone()
        run_id = uuid4()
        migration.prepare(self.db, run_id, [selected])
        calls = []
        def crash(story_id=None):
            calls.append(story_id)
            raise RuntimeError("simulated crash before write")
        def deliver(story_id=None):
            calls.append(story_id)
            self.db.execute("""UPDATE newsletter_publications SET status='published',delivered_at=now(),
                ghost_id='aaaaaaaaaaaaaaaaaaaaaaaa',published_revision=1 WHERE story_id=%s""", (story_id,))
            return True
        with patch.dict(os.environ, {"EPINEWS_GHOST_ONLY": "true"}), patch("newsletter.publication.enabled", return_value=True), patch(
                "newsletter.publication.configuration_error", return_value=None):
            with patch("newsletter.publication.process_publication", crash), self.assertRaises(RuntimeError):
                migration.resume(self.db, run_id)
            self.assertTrue(self.db.execute("SELECT ghost_only FROM newsletter_publications WHERE story_id=%s", (selected,)).fetchone()["ghost_only"])
            identity = self.db.execute("SELECT integration_id FROM newsletter_publications WHERE story_id=%s", (selected,)).fetchone()
            self.assertEqual(migration.run_record(self.db, run_id)["outcomes"][str(selected)]["state"], "queued")
            with patch("newsletter.publication.process_publication", deliver):
                migration.resume(self.db, run_id)
                migration.resume(self.db, run_id)
            self.assertEqual(calls, [selected, selected])
            self.assertEqual(self.db.execute("SELECT integration_id FROM newsletter_publications WHERE story_id=%s", (selected,)).fetchone(), identity)
        self.assertEqual(self.db.execute("SELECT * FROM newsletter_stories WHERE id=%s", (selected,)).fetchone(), original)
        self.assertEqual(self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (unrelated,)).fetchone(), unrelated_before)
        self.assertEqual(migration.run_record(self.db, run_id)["outcomes"][str(selected)]["state"], "handoff_complete")

    def test_changed_rejected_and_ambiguous_rows_block_without_mutation(self):
        changed, rejected, ambiguous, eligible = [self.story() for _ in range(4)]
        run_id = uuid4()
        migration.prepare(self.db, run_id, [changed, rejected, ambiguous, eligible])
        self.db.execute("UPDATE newsletter_stories SET revision=revision+1 WHERE id=%s", (changed,))
        self.db.execute("UPDATE newsletter_stories SET review_status='rejected' WHERE id=%s", (rejected,))
        self.publication(ambiguous, status="blocked", mutation_pending=True, sent_revision=1)
        before = self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (ambiguous,)).fetchone()
        calls = []
        def scoped(story_id=None):
            calls.append(story_id)
            return False
        with patch.dict(os.environ, {"EPINEWS_GHOST_ONLY": "true"}), patch("newsletter.publication.enabled", return_value=True), patch(
                "newsletter.publication.configuration_error", return_value=None), patch("newsletter.publication.process_publication", scoped):
            result = migration.resume(self.db, run_id)
        self.assertEqual(calls, [eligible])
        self.assertEqual({int(key): value["state"] for key, value in result["outcomes"].items()},
                         {changed: "snapshot_changed", rejected: "rejected", ambiguous: "uncertain_write_reconcile_first", eligible: "pending"})
        self.assertEqual(self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (ambiguous,)).fetchone(), before)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM newsletter_publications WHERE story_id=ANY(%s)",
                                        ([changed, rejected],)).fetchone()["n"], 0)

    def test_missing_scope_hook_fails_before_intent(self):
        selected = self.story()
        run_id = uuid4()
        migration.prepare(self.db, run_id, [selected])
        def global_only():
            self.fail("Never call global publication")
        with patch("newsletter.publication.process_publication", global_only), self.assertRaises(OperatorError):
            migration.resume(self.db, run_id)
        self.assertIsNone(self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (selected,)).fetchone())

    def test_existing_draft_identity_reused_and_missing_checkpoint_identity_blocks(self):
        selected = self.story()
        self.publication(selected, status="failed")
        before = self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (selected,)).fetchone()
        run_id = uuid4()
        migration.prepare(self.db, run_id, [selected])
        calls = []
        def scoped(story_id=None):
            calls.append(story_id)
            return False
        with patch.dict(os.environ, {"EPINEWS_GHOST_ONLY": "true"}), patch("newsletter.publication.enabled", return_value=True), patch(
                "newsletter.publication.configuration_error", return_value=None), patch("newsletter.publication.process_publication", scoped):
            migration.resume(self.db, run_id)
            self.assertEqual(self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (selected,)).fetchone(),
                             {**before, "ghost_only": True})
            self.db.execute("DELETE FROM newsletter_publications WHERE story_id=%s", (selected,))
            result = migration.resume(self.db, run_id)
        self.assertEqual(calls, [selected])
        self.assertEqual(result["outcomes"][str(selected)]["state"], "outbox_identity_changed")
        self.assertIsNone(self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (selected,)).fetchone())

    def test_processing_is_excluded_from_inventory_and_new_preparation_even_if_expired(self):
        now = datetime.now(timezone.utc)
        expired, live = self.story(), self.story()
        self.publication(expired, status="processing", lease_until=now - timedelta(minutes=1), claim_token=uuid4())
        self.publication(live, status="processing", lease_until=now + timedelta(minutes=10), claim_token=uuid4())
        before = self.db.execute("SELECT * FROM newsletter_publications ORDER BY story_id").fetchall()
        report = migration.inventory(self.db)
        self.assertEqual(report["eligible_ids"], [])
        self.assertEqual([row["exclusion"] for row in report["items"]], ["processing", "processing"])
        self.assertEqual([row["lease_until"] for row in report["items"]], [row["lease_until"] for row in before])
        for story_id in (expired, live):
            with self.assertRaises(OperatorError):
                migration.prepare(self.db, uuid4(), [story_id])
        self.assertEqual(self.db.execute("SELECT * FROM newsletter_publications ORDER BY story_id").fetchall(), before)

    def test_actual_scoped_recovery_of_prepared_expired_claim_preserves_live_barriers_and_unrelated(self):
        expired, live, ambiguous, changed, identity_changed, unrelated = [self.story() for _ in range(6)]
        for story_id in (expired, live, ambiguous, changed, identity_changed, unrelated):
            self.publication(story_id)
        run_id = uuid4()
        selected = [expired, live, ambiguous, changed, identity_changed]
        migration.prepare(self.db, run_id, selected)
        snapshots = self.db.execute("SELECT * FROM newsletter_stories ORDER BY id").fetchall()
        jobs = self.db.execute("SELECT * FROM newsletter_jobs ORDER BY id").fetchall()
        assessments = self.db.execute("SELECT * FROM newsletter_assessments ORDER BY id").fetchall()
        now = datetime.now(timezone.utc)
        self.db.execute("""UPDATE newsletter_publications SET status='processing',claim_token=%s,
            lease_until=%s,attempts=1 WHERE story_id=ANY(%s)""",
                        (uuid4(), now - timedelta(minutes=1), [expired, ambiguous, changed, identity_changed, unrelated]))
        self.db.execute("UPDATE newsletter_publications SET status='processing',claim_token=%s,lease_until=%s WHERE story_id=%s",
                        (uuid4(), now + timedelta(minutes=10), live))
        self.db.execute("UPDATE newsletter_publications SET mutation_pending=true,sent_revision=1 WHERE story_id=%s", (ambiguous,))
        self.db.execute("UPDATE newsletter_stories SET revision=revision+1 WHERE id=%s", (changed,))
        self.db.execute("UPDATE newsletter_publications SET integration_id=%s WHERE story_id=%s", (uuid4(), identity_changed))
        protected = [live, ambiguous, changed, identity_changed, unrelated]
        before = self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=ANY(%s) ORDER BY story_id", (protected,)).fetchall()
        identity = self.db.execute("SELECT integration_id FROM newsletter_publications WHERE story_id=%s", (expired,)).fetchone()["integration_id"]
        requests = []
        def ghost_request(client, method, path, **kwargs):
            requests.append(method)
            if method == "GET":
                return []
            post = kwargs["json"]["posts"][0]
            self.assertEqual(post["status"], "draft")
            self.assertIn("#jev-original-snapshot-unavailable", [tag["name"] for tag in post["tags"]])
            return [{**post, "id": "a" * 24, "updated_at": "2026-10-12T00:00:00Z",
                     "url": "https://news.test/draft/", "tags": [
                         {**tag, "id": f"{index:024x}", "slug": tag.get("slug", f"topic-{index}"),
                          "visibility": "internal" if tag["name"].startswith("#") else "public"}
                         for index, tag in enumerate(post["tags"], 1)]}]
        with patch.dict(os.environ, {"EPINEWS_GHOST_ONLY": "true"}), patch("newsletter.publication.enabled", return_value=True), patch(
                "newsletter.publication.configuration_error", return_value=None), patch("newsletter.publication.assessment.enabled", return_value=False), patch(
                "newsletter.publication.prepare_image", return_value=True), patch("newsletter.publication.request", ghost_request):
            result = migration.resume(self.db, run_id)
        self.assertEqual(requests, ["GET"])
        completed = self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (expired,)).fetchone()
        self.assertEqual(completed["integration_id"], identity)
        self.assertTrue(completed["ghost_only"])
        self.assertIsNone(completed["assessment_tags"])
        self.assertIsNone(completed["delivered_at"])
        self.assertFalse(completed["mutation_pending"])
        self.assertIsNone(completed["claim_token"])
        self.assertIsNone(completed["lease_until"])
        self.assertEqual(self.db.execute("SELECT * FROM newsletter_publications WHERE story_id=ANY(%s) ORDER BY story_id", (protected,)).fetchall(), before)
        events = self.db.execute("""SELECT s.id,e.event FROM newsletter_events e JOIN newsletter_stories s ON s.job_id=e.job_id
            WHERE e.event IN ('publication_recovered','publication_started') ORDER BY e.id""").fetchall()
        self.assertEqual(events, [{"id": expired, "event": "publication_recovered"}, {"id": expired, "event": "publication_started"}])
        self.assertEqual({int(key): value["state"] for key, value in result["outcomes"].items()},
                         {expired: "failed", live: "processing", ambiguous: "uncertain_write_reconcile_first",
                          changed: "snapshot_changed", identity_changed: "outbox_identity_changed"})
        self.assertEqual(self.db.execute("SELECT * FROM newsletter_jobs ORDER BY id").fetchall(), jobs)
        self.assertEqual(self.db.execute("SELECT * FROM newsletter_assessments ORDER BY id").fetchall(), assessments)
        expected_snapshots = [{**row, "revision": row["revision"] + 1} if row["id"] == changed else row for row in snapshots]
        self.assertEqual(self.db.execute("SELECT * FROM newsletter_stories ORDER BY id").fetchall(), expected_snapshots)


if __name__ == "__main__":
    unittest.main()
