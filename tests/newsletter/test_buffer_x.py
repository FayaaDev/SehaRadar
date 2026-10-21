"""Real isolated PostgreSQL and synthetic Ghost/Buffer HTTP; no live sends."""

import base64
import ast
import contextlib
import io
import json
import os
import runpy
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from newsletter import buffer_x as b, publication
from newsletter.db import connect, initialize


REAL_CLIENT = httpx.Client
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNIaFgAAALEAYFIUgTEAAAAAElFTkSuQmCC")
SECRET = "synthetic-buffer-secret"
IMAGE = "https://news.test/content/images/2026/10/source.png"


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class BufferXTests(unittest.TestCase):
    def setUp(self):
        self.schema = "buffer_x_test_" + uuid4().hex
        env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PGOPTIONS": "-c search_path=" + self.schema,
            "BUFFER_PUBLISHING_ENABLED": "true", "BUFFER_API_KEY": SECRET, "BUFFER_X_CHANNEL_ID": "",
            "GHOST_API_URL": "http://ghost:2368", "GHOST_PUBLIC_URL": "https://news.test",
            "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64,
            "GHOST_PUBLISHING_ENABLED": "false", "ASSESSMENT_ENABLED": "false",
        })
        env.start()
        self.addCleanup(env.stop)
        with connect() as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        initialize()
        self.posts = {}
        self.requests = []
        self.creates = []
        self.channels = [self.channel()]
        self.create_status = "sending"
        self.read_status = "sent"
        self.failure = None
        self.create_id = "buffer-one"
        self.on_create = None
        self.on_image = None
        self.read_override = {}
        client = patch.object(b.httpx, "Client", side_effect=lambda **kw: REAL_CLIENT(
            transport=httpx.MockTransport(self.respond), **kw))
        client.start()
        self.addCleanup(client.stop)

    def drop_schema(self):
        with connect() as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    @staticmethod
    def channel(**changes):
        return {"id": "x-one", "service": "twitter", "organizationId": "org-one",
                "isDisconnected": False, "isLocked": False, **changes}

    def respond(self, request):
        self.requests.append(request)
        if request.url.host == "ghost":
            self.assertEqual(request.method, "GET", "Buffer must never mutate Ghost")
            if self.failure == "ghost":
                return httpx.Response(503, text=SECRET)
            slug = request.url.params["filter"].removeprefix("tag:")
            return httpx.Response(200, json={"posts": [p for p in self.posts.values()
                if any(t["slug"] == slug for t in p["tags"])]})
        if request.url.host == "news.test":
            self.assertEqual(request.method, "GET")
            self.assertNotIn("authorization", request.headers)
            if self.on_image:
                self.on_image()
            return httpx.Response(503 if self.failure == "image" else 200,
                                  content=b"not an image" if self.failure == "corrupt_image" else PNG)
        self.assertEqual(str(request.url), b.API_URL)
        self.assertEqual(request.headers["Authorization"], "Bearer " + SECRET)
        body = json.loads(request.content)
        query = body["query"]
        if "createPost" in query:
            self.creates.append(body["variables"]["input"])
            if self.on_create:
                self.on_create()
            if self.failure == "create_timeout":
                raise httpx.ReadTimeout(SECRET, request=request)
            if self.failure == "create_rejected":
                return httpx.Response(200, json={"data": {"createPost": {
                    "__typename": "MutationError", "message": SECRET}}})
            if self.failure == "create_invalid":
                return httpx.Response(200, json={"errors": [{"message": SECRET}]})
            result = {"createPost": {"__typename": "PostActionSuccess", "post": {
                "id": self.create_id, "status": self.create_status, "externalLink": None}}}
        elif "BufferXPost" in query:
            if self.failure == "read":
                raise httpx.ReadTimeout(SECRET, request=request)
            result = {"post": {"id": "buffer-one", "status": self.read_status,
                "externalLink": "https://x.com/news/status/123" if self.read_status == "sent" else None,
                "channelId": "x-one", "text": self.creates[0]["text"], **self.read_override}}
        elif "channels(" in query:
            result = {"channels": self.channels}
        else:
            self.assertIn("organizations", query)
            result = {"account": {"organizations": [{"id": "org-one"}]}}
        return httpx.Response(200, json={"data": result})

    def fixture(self, *, delivered=True, **changes):
        with connect() as db:
            column = db.execute("SELECT min(id) AS id FROM newsletter_columns").fetchone()["id"]
            job = db.execute("""INSERT INTO newsletter_jobs
                (snapshot_id,source_title,source_url,captured_at,raw_content)
                VALUES (%s,'Source','https://source.test/article',clock_timestamp(),'Saved source') RETURNING id""",
                (str(uuid4()),)).fetchone()["id"]
            story = db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body)
                VALUES (%s,%s,'Saved headline','Saved body') RETURNING id""", (job, column)).fetchone()["id"]
            row = db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,ghost_only)
                VALUES (%s,%s,'draft',true) RETURNING *""", (story, uuid4())).fetchone()
        tag = publication.identity_tag(row)
        self.posts[story] = {"id": uuid4().hex[:24], "status": "published", "visibility": "public",
            "type": "post", "title": "عنوان المحرر الحالي", "html": "<p>Current edited article.</p>",
            "url": "https://news.test/article-" + str(story) + "/", "feature_image": IMAGE,
            "published_at": datetime.now(timezone.utc).isoformat(), "updated_at": "2026-10-20T12:00:00Z",
            "tags": [{"id": uuid4().hex[:24], "slug": tag, "name": "#" + tag, "visibility": "internal"}],
            **changes}
        if delivered:
            with connect() as db:
                db.execute("""UPDATE newsletter_publications SET ghost_id=%s,
                    delivered_at=clock_timestamp(),published_revision=1 WHERE story_id=%s""",
                    (self.posts[story]["id"], story))
        return story

    def row(self, story):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_buffer_x_outbox WHERE story_id=%s", (story,)).fetchone()

    def state(self):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_buffer_x_state WHERE id=1").fetchone()

    def due(self, story):
        with connect() as db:
            db.execute("UPDATE newsletter_buffer_x_outbox SET available_at=clock_timestamp() WHERE story_id=%s", (story,))

    def activate(self):
        self.assertFalse(b.process_buffer_x())
        self.assertIsNotNone(self.state()["activated_at"])

    def new_story(self, **changes):
        self.activate()
        return self.fixture(**changes)

    def test_disabled_does_not_connect_or_make_http_calls(self):
        with patch.dict(os.environ, {"BUFFER_PUBLISHING_ENABLED": "false"}), patch.object(b, "connect") as db:
            self.assertFalse(b.process_buffer_x())
        db.assert_not_called()
        self.assertEqual(self.requests, [])

    def test_actual_public_baseline_is_excluded_even_when_saved_intent_is_draft(self):
        story = self.fixture(delivered=False)
        self.assertFalse(b.process_buffer_x())
        self.assertEqual(self.row(story)["status"], "excluded")
        self.assertEqual(self.row(story)["reason_code"], "activation_baseline")
        initialize()
        self.assertFalse(b.process_buffer_x())
        self.assertEqual(self.creates, [])

    def test_never_delivered_intents_do_not_enroll_or_make_ghost_checks(self):
        stories = [self.fixture(delivered=False) for _ in range(12)]
        self.posts.clear()
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET status='blocked',error='saved rejection'")
        self.activate()
        later = self.fixture(delivered=False)
        del self.posts[later]
        stories.append(later)
        before = len(self.requests)
        for _ in range(2):
            self.assertFalse(b.process_buffer_x())
        self.assertEqual(len(self.requests), before)
        self.assertTrue(all(self.row(story) is None for story in stories))
        story = self.fixture()
        self.assertTrue(b.process_buffer_x())
        self.assertEqual(self.row(story)["status"], "submitted")
        self.assertEqual(len(self.creates), 1)

    def test_existing_undelivered_waiter_sleeps_until_delivery_acknowledgement(self):
        self.activate()
        story = self.fixture(delivered=False, status="draft", published_at=None)
        with connect() as db:
            db.execute("""INSERT INTO newsletter_buffer_x_outbox(story_id,reason_code)
                VALUES (%s,'awaiting_public_news')""", (story,))
        before = self.row(story)
        requests = len(self.requests)
        self.assertFalse(b.process_buffer_x())
        self.assertEqual(self.row(story), before)
        self.assertEqual(len(self.requests), requests)
        with connect() as db:
            db.execute("""UPDATE newsletter_publications SET ghost_id=%s,
                delivered_at=clock_timestamp(),published_revision=1 WHERE story_id=%s""",
                (self.posts[story]["id"], story))
        self.assertTrue(b.process_buffer_x())
        self.assertEqual(self.row(story)["reason_code"], "awaiting_public_news")
        self.posts[story].update(status="published", published_at=datetime.now(timezone.utc).isoformat())
        self.due(story)
        self.assertTrue(b.process_buffer_x())
        self.assertEqual(len(self.creates), 1)

    def test_excluded_legacy_record_stays_excluded_even_after_delivery(self):
        self.activate()
        story = self.fixture(delivered=False)
        with connect() as db:
            db.execute("""INSERT INTO newsletter_buffer_x_outbox(story_id,status,reason_code)
                VALUES (%s,'excluded','legacy_undelivered')""", (story,))
        saved = self.row(story)
        with connect() as db:
            db.execute("""UPDATE newsletter_publications SET ghost_id=%s,
                delivered_at=clock_timestamp(),published_revision=1 WHERE story_id=%s""",
                (self.posts[story]["id"], story))
        initialize()
        self.assertFalse(b.process_buffer_x())
        self.assertEqual(self.row(story), saved)
        self.assertEqual(self.creates, [])

    def test_buffer_readback_does_not_depend_on_saved_ghost_delivery_markers(self):
        story = self.new_story()
        self.assertTrue(b.process_buffer_x())
        with connect() as db:
            db.execute("""UPDATE newsletter_publications SET ghost_id=NULL,delivered_at=NULL,
                published_revision=0 WHERE story_id=%s""", (story,))
        self.due(story)
        self.assertTrue(b.process_buffer_x())
        self.assertEqual(self.row(story)["status"], "sent")
        self.assertEqual(len(self.creates), 1)

    def test_uncertain_ghost_create_waits_for_publication_reconciliation(self):
        self.activate()
        story = self.fixture(delivered=False)
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET mutation_pending=true WHERE story_id=%s", (story,))
        requests = len(self.requests)
        self.assertFalse(b.process_buffer_x())
        self.assertIsNone(self.row(story))
        self.assertEqual(len(self.requests), requests)
        with connect() as db:
            db.execute("""UPDATE newsletter_publications SET ghost_id=%s,mutation_pending=false,
                delivered_at=clock_timestamp(),published_revision=1 WHERE story_id=%s""",
                (self.posts[story]["id"], story))
        self.assertTrue(b.process_buffer_x())
        self.assertEqual(len(self.creates), 1)

    def test_fixed_historical_cohort_exclusion_is_exact_and_idempotent(self):
        self.activate()
        script = Path(__file__).resolve().parents[2] / "deployment/buffer_x_exclude_legacy.py"
        # Extract only the literal allowlist without executing the migration yet.
        tree = ast.parse(script.read_text())
        ids = ast.literal_eval(next(node.value for node in tree.body
            if isinstance(node, ast.Assign) and node.targets[0].id == "IDS"))
        for story in ids:
            with connect() as db:
                db.execute("SELECT setval('newsletter_stories_id_seq',%s,false)", (story,))
            self.assertEqual(self.fixture(delivered=False), story)
        self.posts.clear()
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET status='blocked',error='saved rejection'")
            db.execute("""INSERT INTO newsletter_buffer_x_outbox(story_id,reason_code)
                SELECT story_id,'awaiting_public_news' FROM newsletter_publications""")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            runpy.run_path(str(script))
        self.assertEqual(json.loads(output.getvalue())["updated"], 61)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            runpy.run_path(str(script))
        self.assertEqual(json.loads(output.getvalue())["updated"], 0)
        self.assertFalse(b.process_buffer_x())
        self.assertTrue(all(self.row(story)["reason_code"] == "legacy_undelivered" for story in ids))
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET ghost_id='unexpected' WHERE story_id=%s", (ids[0],))
        with self.assertRaises(AssertionError), contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(script))

    def test_actual_draft_remains_eligible_after_human_publication(self):
        story = self.fixture(status="draft", published_at=None)
        self.assertTrue(b.process_buffer_x())
        self.assertEqual(self.row(story)["status"], "waiting")
        self.assertEqual(self.creates, [])
        self.posts[story].update(status="published", published_at=datetime.now(timezone.utc).isoformat())
        self.due(story)
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "submitted")
        self.assertEqual(len(self.creates), 1)

    def test_newly_discovered_old_public_post_is_not_backfilled(self):
        story = self.new_story(published_at=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat())
        b.process_buffer_x()
        self.assertEqual(self.row(story)["reason_code"], "before_activation")
        self.assertEqual(self.creates, [])

    def test_new_publication_in_activation_second_is_submitted(self):
        self.activate()
        story = self.fixture(published_at=self.state()["activated_at"].replace(microsecond=0).isoformat())
        self.assertTrue(b.process_buffer_x())
        self.assertEqual(self.row(story)["status"], "submitted")
        self.assertIsNone(self.row(story)["reason_code"])
        self.assertEqual(len(self.creates), 1)

    def test_baseline_read_failure_is_atomic_and_retryable(self):
        story = self.fixture()
        self.failure = "ghost"
        self.assertFalse(b.process_buffer_x())
        self.assertIsNone(self.state()["activated_at"])
        self.assertIsNone(self.row(story))
        self.assertEqual(self.state()["error"], "ghost_baseline_unavailable")
        self.failure = None
        self.assertFalse(b.process_buffer_x())
        self.assertEqual(self.row(story)["status"], "excluded")

    def test_historical_deleted_identity_never_becomes_new_work(self):
        story = self.fixture()
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET ghost_id=%s,delivered_at=clock_timestamp() WHERE story_id=%s",
                       (self.posts[story]["id"], story))
        del self.posts[story]
        self.assertFalse(b.process_buffer_x())
        self.assertEqual(self.row(story)["reason_code"], "historical_missing")
        self.assertEqual(self.creates, [])

    def test_missing_image_retries_and_uses_later_editor_image(self):
        story = self.new_story(feature_image=None)
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "waiting")
        self.assertEqual(self.row(story)["reason_code"], "awaiting_image")
        self.assertFalse(self.row(story)["mutation_pending"])
        self.assertEqual(self.creates, [])
        self.posts[story]["feature_image"] = IMAGE.replace("source", "editor")
        self.due(story)
        b.process_buffer_x()
        self.assertEqual(self.creates[0]["assets"], [{"image": {"url": self.posts[story]["feature_image"]}}])

    def test_exact_current_headline_url_image_and_immediate_automatic_payload(self):
        story = self.new_story()
        b.process_buffer_x()
        self.assertEqual(self.creates, [{"channelId": "x-one", "text": "عنوان المحرر الحالي\n" + self.posts[story]["url"],
            "mode": "shareNow", "schedulingType": "automatic", "assets": [{"image": {"url": IMAGE}}]}])
        self.assertEqual(self.row(story)["payload"], self.creates[0])
        self.assertEqual(self.row(story)["ghost_post_id"], self.posts[story]["id"])

    def test_existing_generated_image_does_not_wait_for_image_job_completion(self):
        story = self.new_story(feature_image=IMAGE.replace("source", "generated"))
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET image_completed=false WHERE story_id=%s", (story,))
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "submitted")
        self.assertEqual(len(self.creates), 1)

    def test_weekly_scheduled_private_page_and_missing_posts_never_create(self):
        self.activate()
        cases = [{"status": "scheduled"}, {"status": "draft"}, {"visibility": "members"},
                 {"visibility": "paid"}, {"visibility": "tiers"}, {"type": "page"}]
        for changes in cases:
            story = self.fixture(**changes)
            with self.subTest(changes=changes):
                b.process_buffer_x()
                self.assertEqual(self.row(story)["status"], "waiting")
        weekly = self.fixture()
        self.posts[weekly]["tags"].append({"id": uuid4().hex[:24], "slug": "weekly-newsletter",
                                           "name": "Weekly", "visibility": "public"})
        missing = self.fixture()
        del self.posts[missing]
        b.process_buffer_x()
        b.process_buffer_x()
        self.assertEqual(self.row(weekly)["status"], "waiting")
        self.assertEqual(self.row(missing)["status"], "waiting")
        self.assertEqual(self.creates, [])

    def test_empty_channel_selects_only_connected_unlocked_twitter(self):
        self.channels += [self.channel(id="instagram", service="instagram"),
                          self.channel(id="disconnected", isDisconnected=True), self.channel(id="locked", isLocked=True)]
        self.activate()
        self.assertEqual(self.state()["channel_id"], "x-one")

    def test_ambiguous_disconnected_and_empty_channels_do_not_activate(self):
        for channels in ([], [self.channel(), self.channel(id="x-two")],
                         [self.channel(isDisconnected=True)], [self.channel(isLocked=True)]):
            with self.subTest(channels=channels):
                self.channels = channels
                self.assertFalse(b.process_buffer_x())
                self.assertIsNone(self.state()["activated_at"])
                self.assertEqual(self.state()["error"], "x_channel_not_unambiguous")

    def test_explicit_channel_disambiguates_and_change_cannot_redirect_delivery(self):
        self.channels.append(self.channel(id="x-two"))
        with patch.dict(os.environ, {"BUFFER_X_CHANNEL_ID": "x-one"}):
            self.activate()
        story = self.fixture()
        with patch.dict(os.environ, {"BUFFER_X_CHANNEL_ID": "x-two"}):
            self.assertFalse(b.process_buffer_x())
        self.assertEqual(self.state()["error"], "activation_channel_changed")
        self.assertIsNone(self.row(story))
        self.assertEqual(self.creates, [])

    def test_disconnected_frozen_channel_retries_without_mutation(self):
        story = self.new_story()
        self.channels[0]["isDisconnected"] = True
        b.process_buffer_x()
        self.assertEqual(self.row(story)["reason_code"], "x_channel_unavailable")
        self.assertFalse(self.row(story)["mutation_pending"])
        self.channels[0]["isDisconnected"] = False
        self.due(story)
        b.process_buffer_x()
        self.assertEqual(len(self.creates), 1)

    def test_ghost_read_failure_retries_without_losing_identity(self):
        story = self.new_story()
        self.failure = "ghost"
        b.process_buffer_x()
        failed = self.row(story)
        self.assertEqual(failed["status"], "failed")
        self.assertGreater(failed["available_at"], failed["checked_at"])
        self.assertIsNone(failed["payload"])
        self.failure = None
        self.due(story)
        b.process_buffer_x()
        self.assertEqual(len(self.creates), 1)

    def test_image_http_and_corrupt_bytes_fail_before_create(self):
        self.activate()
        for failure in ("image", "corrupt_image"):
            with self.subTest(failure=failure):
                story = self.fixture()
                self.failure = failure
                b.process_buffer_x()
                self.assertEqual(self.row(story)["status"], "failed")
                self.assertFalse(self.row(story)["mutation_pending"])
                self.assertEqual(self.creates, [])

    def test_unknown_create_never_duplicates_even_after_initialize_and_ghost_edits(self):
        story = self.new_story()
        self.failure = "create_timeout"
        b.process_buffer_x()
        saved = self.row(story)
        self.assertEqual(saved["status"], "held")
        self.assertTrue(saved["mutation_pending"])
        self.assertIsNone(saved["buffer_post_id"])
        self.failure = None
        self.posts[story]["title"] = "New editor headline"
        initialize()
        self.due(story)
        self.assertFalse(b.process_buffer_x())
        self.assertEqual(self.row(story)["payload"], saved["payload"])
        self.assertEqual(len(self.creates), 1)

    def test_provider_rejection_and_graphql_errors_are_redacted_and_never_recreated(self):
        self.activate()
        for failure in ("create_rejected", "create_invalid"):
            with self.subTest(failure=failure):
                story = self.fixture()
                self.failure = failure
                b.process_buffer_x()
                self.assertEqual(self.row(story)["status"], "held")
                self.assertNotIn(SECRET, str(self.row(story)))
                self.assertNotIn(SECRET, str(self.state()))
                self.due(story)
                self.assertFalse(b.process_buffer_x())
        self.assertEqual(len(self.creates), 2)

    def test_submitted_read_failure_retries_read_only_then_records_sent(self):
        story = self.new_story()
        b.process_buffer_x()
        submitted = self.row(story)
        self.assertEqual(submitted["status"], "submitted")
        self.assertIsNotNone(submitted["submitted_at"])
        self.failure = "read"
        self.due(story)
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "failed")
        self.assertEqual(self.row(story)["buffer_post_id"], "buffer-one")
        self.failure = None
        self.due(story)
        b.process_buffer_x()
        sent = self.row(story)
        self.assertEqual(sent["status"], "sent")
        self.assertEqual(sent["external_link"], "https://x.com/news/status/123")
        self.assertIsNotNone(sent["sent_at"])
        self.assertEqual(sent["submitted_at"], submitted["submitted_at"])
        self.assertEqual(len(self.creates), 1)

    def test_known_statuses_have_distinct_durable_outcomes(self):
        self.activate()
        for remote, local in (("sending", "submitted"), ("scheduled", "submitted"), ("sent", "sent"),
                              ("error", "error"), ("draft", "held"), ("needs_approval", "held")):
            with self.subTest(remote=remote):
                story = self.fixture()
                self.create_status = remote
                self.create_id = "buffer-" + str(story)
                with connect() as db:
                    db.execute("UPDATE newsletter_buffer_x_outbox SET available_at=clock_timestamp()+interval '1 day'")
                b.process_buffer_x()
                self.assertEqual(self.row(story)["status"], local)
                self.assertEqual(self.row(story)["buffer_status"], remote)

    def test_known_error_can_be_reconciled_after_operator_rearms_readback(self):
        story = self.new_story()
        self.create_status = "error"
        b.process_buffer_x()
        self.assertEqual(self.row(story)["reason_code"], "buffer_publish_error")
        self.due(story)
        self.assertFalse(b.process_buffer_x())
        with connect() as db:
            db.execute("UPDATE newsletter_buffer_x_outbox SET status='submitted' WHERE story_id=%s", (story,))
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "sent")
        self.assertEqual(len(self.creates), 1)

    def test_operator_attached_unknown_id_only_reconciles(self):
        story = self.new_story()
        self.failure = "create_timeout"
        b.process_buffer_x()
        with connect() as db:
            db.execute("UPDATE newsletter_buffer_x_outbox SET buffer_post_id='buffer-one',available_at=clock_timestamp() WHERE story_id=%s", (story,))
        self.failure = None
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "sent")
        self.assertFalse(self.row(story)["mutation_pending"])
        self.assertEqual(len(self.creates), 1)

    def test_readback_identity_mismatch_cannot_authorize_another_create(self):
        story = self.new_story()
        b.process_buffer_x()
        for changes in ({"id": "wrong"}, {"text": "changed"}, {"channelId": "other"}, {"status": "unknown"}):
            with self.subTest(changes=changes):
                self.read_override = changes
                self.due(story)
                b.process_buffer_x()
                self.assertEqual(self.row(story)["status"], "failed")
                self.assertEqual(self.row(story)["buffer_post_id"], "buffer-one")
        self.assertEqual(len(self.creates), 1)

    def test_ghost_edit_during_image_read_prevents_stale_create(self):
        story = self.new_story()
        self.on_image = lambda: self.posts[story].update(title="Changed during image read")
        b.process_buffer_x()
        self.assertEqual(self.row(story)["reason_code"], "ghost_changed_before_create")
        self.assertEqual(self.creates, [])

    def test_precreate_barrier_is_committed_visible_to_other_connection(self):
        story = self.new_story()
        observed = []
        self.on_create = lambda: observed.append(self.row(story))
        b.process_buffer_x()
        self.assertEqual(len(observed), 1)
        self.assertTrue(observed[0]["mutation_pending"])
        self.assertEqual(observed[0]["payload"], self.creates[0])
        self.assertIsNotNone(observed[0]["claim_token"])

    def test_concurrent_processors_create_once(self):
        story = self.new_story()
        entered, release = threading.Event(), threading.Event()
        def block():
            entered.set()
            self.assertTrue(release.wait(10))
        self.on_create = block
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(b.process_buffer_x)
            try:
                self.assertTrue(entered.wait(10))
                self.assertFalse(pool.submit(b.process_buffer_x).result(timeout=10))
            finally:
                release.set()
            self.assertTrue(first.result(timeout=10))
        self.assertEqual(len(self.creates), 1)
        self.assertEqual(self.row(story)["attempts"], 1)

    def test_lost_lease_before_barrier_prevents_network_mutation(self):
        story = self.new_story()
        def expire():
            with connect() as db:
                db.execute("UPDATE newsletter_buffer_x_outbox SET lease_until=clock_timestamp()-interval '1 second' WHERE story_id=%s", (story,))
        self.on_image = expire
        b.process_buffer_x()
        self.assertEqual(self.creates, [])
        self.assertFalse(self.row(story)["mutation_pending"])

    def test_expired_claim_without_mutation_retries_and_known_id_only_reads(self):
        story = self.new_story()
        with connect() as db:
            db.execute("""INSERT INTO newsletter_buffer_x_outbox(story_id,status,claim_token,lease_until)
                VALUES (%s,'processing',%s,clock_timestamp()-interval '1 second')""", (story, uuid4()))
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "submitted")
        with connect() as db:
            db.execute("""UPDATE newsletter_buffer_x_outbox SET status='processing',claim_token=%s,
                lease_until=clock_timestamp()-interval '1 second',available_at=clock_timestamp() WHERE story_id=%s""",
                (uuid4(), story))
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "sent")
        self.assertEqual(len(self.creates), 1)

    def test_saved_payload_change_holds_before_mutation(self):
        story = self.new_story()
        payload = b.post_payload(self.posts[story], "x-one")
        with connect() as db:
            db.execute("""INSERT INTO newsletter_buffer_x_outbox(story_id,payload,channel_id,ghost_post_id)
                VALUES (%s,%s,'x-one',%s)""", (story, Jsonb(payload), self.posts[story]["id"]))
        self.posts[story]["feature_image"] = IMAGE.replace("source", "editor")
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "held")
        self.assertEqual(self.row(story)["reason_code"], "ghost_payload_changed")
        self.assertEqual(self.row(story)["payload"], payload)
        self.assertEqual(self.creates, [])

    def test_delete_action_before_final_barrier_prevents_create(self):
        story = self.new_story()
        def delete_action():
            with connect() as db:
                event = db.execute("""INSERT INTO newsletter_feedback_events(story_id,label,snapshot)
                    VALUES (%s,'ignore','{}') RETURNING id""", (story,)).fetchone()["id"]
                db.execute("""INSERT INTO newsletter_draft_actions(ghost_post_id,event_id,action,result)
                    VALUES (%s,%s,'delete','{}')""", (self.posts[story]["id"], event))
        self.on_image = delete_action
        b.process_buffer_x()
        self.assertEqual(self.row(story)["reason_code"], "ghost_deleted")
        self.assertEqual(self.creates, [])

    def test_unpublication_during_final_read_prevents_create(self):
        story = self.new_story()
        self.on_image = lambda: self.posts[story].update(status="draft")
        b.process_buffer_x()
        self.assertEqual(self.row(story)["reason_code"], "ghost_changed_before_create")
        self.assertEqual(self.creates, [])

    def test_unknown_create_barrier_cannot_be_cleared_in_database(self):
        story = self.new_story()
        self.failure = "create_timeout"
        b.process_buffer_x()
        with connect() as db:
            with self.assertRaises(psycopg.Error):
                db.execute("UPDATE newsletter_buffer_x_outbox SET mutation_pending=false WHERE story_id=%s", (story,))
        self.assertTrue(self.row(story)["mutation_pending"])

    def test_invalid_configuration_never_contacts_provider_and_is_redacted(self):
        for key, channel in (("", ""), ("secret\ninvalid", ""), (SECRET, "bad/channel")):
            with self.subTest(key=key, channel=channel), patch.dict(os.environ, {
                    "BUFFER_API_KEY": key, "BUFFER_X_CHANNEL_ID": channel}):
                self.assertFalse(b.process_buffer_x())
                self.assertEqual(self.state()["error"], "configuration_invalid")
        self.assertEqual(self.requests, [])

    def test_noncanonical_article_and_image_urls_never_create(self):
        self.activate()
        cases = [("url", "https://other.test/article/"), ("url", "https://news.test/p/preview/"),
                 ("url", "https://news.test/article/?token=private"),
                 ("feature_image", "https://other.test/photo.png"),
                 ("feature_image", "https://news.test/content/images/../secret.png")]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                story = self.fixture(**{field: value})
                b.process_buffer_x()
                self.assertEqual(self.row(story)["status"], "failed")
                self.assertFalse(self.row(story)["mutation_pending"])
        self.assertEqual(self.creates, [])

    def test_stale_finish_cannot_replace_new_owner_or_clear_barrier(self):
        story = self.new_story()
        self.failure = "create_timeout"
        b.process_buffer_x()
        token = uuid4()
        with connect() as db:
            db.execute("UPDATE newsletter_buffer_x_outbox SET status='processing',claim_token=%s,lease_until=clock_timestamp()+interval '1 minute' WHERE story_id=%s", (token, story))
            self.assertIsNone(b.finish(db, {"story_id": story}, uuid4(), "sent", post={"id": "wrong", "status": "sent"}))
        self.assertEqual(self.row(story)["claim_token"], token)
        self.assertTrue(self.row(story)["mutation_pending"])
        self.assertIsNone(self.row(story)["buffer_post_id"])

    def test_expired_unknown_claim_recovers_to_hold_without_recreate(self):
        story = self.new_story()
        def expire():
            with connect() as db:
                db.execute("UPDATE newsletter_buffer_x_outbox SET lease_until=clock_timestamp()-interval '1 second' WHERE story_id=%s", (story,))
        self.on_create = expire
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "processing")
        b.process_buffer_x()
        self.assertEqual(self.row(story)["status"], "held")
        self.assertEqual(self.row(story)["reason_code"], "create_outcome_unknown")
        self.assertEqual(len(self.creates), 1)

    def test_initialize_preserves_sent_payload_activation_and_database_immutability(self):
        story = self.new_story()
        self.create_status = "sent"
        b.process_buffer_x()
        before, state = self.row(story), self.state()
        initialize()
        self.assertEqual(self.row(story), before)
        self.assertEqual(self.state(), state)
        statements = [
            "UPDATE newsletter_buffer_x_state SET channel_id='other' WHERE id=1",
            "UPDATE newsletter_buffer_x_state SET activated_at=NULL WHERE id=1",
            "DELETE FROM newsletter_buffer_x_state",
            "UPDATE newsletter_buffer_x_outbox SET payload='{}'::jsonb",
            "UPDATE newsletter_buffer_x_outbox SET buffer_post_id='other'",
            "UPDATE newsletter_buffer_x_outbox SET channel_id='other'",
            "UPDATE newsletter_buffer_x_outbox SET ghost_post_id='other'",
            "DELETE FROM newsletter_buffer_x_outbox",
        ]
        for statement in statements:
            with self.subTest(statement=statement), connect() as db:
                with self.assertRaises(psycopg.Error):
                    db.execute(statement)
        self.assertEqual(self.row(story), before)


class BufferProtocolTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {
            "BUFFER_API_KEY": SECRET, "BUFFER_X_CHANNEL_ID": "",
            "GHOST_API_URL": "http://ghost:2368", "GHOST_PUBLIC_URL": "https://news.test",
            "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64,
        })
        env.start()
        self.addCleanup(env.stop)

    def test_graphql_http_json_and_transport_failures_do_not_leak_provider_secrets(self):
        def respond(request):
            if failure == "timeout":
                raise httpx.ReadTimeout(SECRET, request=request)
            if failure == "json":
                return httpx.Response(200, content=SECRET)
            if failure == "errors":
                return httpx.Response(200, json={"errors": [{"message": SECRET}]})
            return httpx.Response(401, text=SECRET)
        for failure in ("timeout", "json", "errors", "http"):
            with self.subTest(failure=failure), REAL_CLIENT(transport=httpx.MockTransport(respond)) as client:
                with self.assertRaises(b.BufferError) as error:
                    b.graphql(client, "query { account { organizations { id } } }")
                self.assertNotIn(SECRET, str(error.exception))

    def test_channel_response_requires_typed_connection_flags(self):
        for changes in ({"isDisconnected": "false"}, {"isLocked": None}, {"service": None},
                        {"organizationId": "other"}, {"id": "invalid/id"}):
            response = {"channels": [BufferXTests.channel(**changes)]}
            with self.subTest(changes=changes), patch.object(b, "graphql", return_value=response):
                with self.assertRaisesRegex(b.BufferError, "channels_invalid"):
                    b.get_channels(None, "org-one")

    def test_readback_rejects_unknown_status_and_secret_bearing_external_links(self):
        for changes in ({"status": "unknown"}, {"id": "bad/id"},
                        {"externalLink": "https://x.com/status/1?token=" + SECRET},
                        {"externalLink": "https://user:" + SECRET + "@x.com/status/1"},
                        {"externalLink": "http://x.com/status/1"}):
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(b.BufferError, "buffer_post_invalid") as error:
                    b.validated_result({"id": "known", "status": "sent", **changes})
                self.assertNotIn(SECRET, str(error.exception))

    def test_image_redirect_is_not_followed_or_accepted_as_media(self):
        requests = []
        def respond(request):
            requests.append(request)
            return httpx.Response(302, headers={"Location": "https://other.test/private"})
        with REAL_CLIENT(transport=httpx.MockTransport(respond), follow_redirects=False) as client:
            with self.assertRaisesRegex(b.BufferError, "image_unavailable"):
                b.validate_image(client, IMAGE)
        self.assertEqual(len(requests), 1)

    def test_image_larger_than_x_limit_is_not_submitted(self):
        def respond(request):
            return httpx.Response(200, content=PNG + b"x" * b.MAX_X_IMAGE_BYTES)
        with REAL_CLIENT(transport=httpx.MockTransport(respond)) as client:
            with self.assertRaisesRegex(b.BufferError, "image_too_large"):
                b.validate_image(client, IMAGE)


if __name__ == "__main__":
    unittest.main()
