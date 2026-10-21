"""One-shot operator checks: real isolated PostgreSQL, synthetic HTTP only."""

import importlib.util
import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
from psycopg.types.json import Jsonb

import test_buffer_x as fixtures
from newsletter import buffer_x as b
from newsletter.db import connect


spec = importlib.util.spec_from_file_location(
    "buffer_x_live_check", Path(__file__).resolve().parents[2] / "deployment/buffer_x_live_check.py")
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class BufferLiveCheckTests(unittest.TestCase):
    setUp = fixtures.BufferXTests.setUp
    drop_schema = fixtures.BufferXTests.drop_schema
    fixture = fixtures.BufferXTests.fixture
    channel = staticmethod(fixtures.BufferXTests.channel)
    row = fixtures.BufferXTests.row
    state = fixtures.BufferXTests.state

    def respond(self, request):
        if request.url.host == "ghost" and request.url.params.get("limit") == "all":
            self.requests.append(request)
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.params["order"], "published_at desc,id desc")
            return httpx.Response(200, json={"posts": list(reversed(list(self.posts.values())))})
        return fixtures.BufferXTests.respond(self, request)

    def baseline(self, **changes):
        story = self.fixture(**changes)
        with connect() as db:
            db.execute("""UPDATE newsletter_publications SET ghost_id=%s,
                delivered_at=clock_timestamp(),published_revision=1 WHERE story_id=%s""",
                (self.posts[story]["id"], story))
        if self.state()["activated_at"] is None:
            self.assertFalse(b.process_buffer_x())
        else:
            with connect() as db:
                db.execute("""INSERT INTO newsletter_buffer_x_outbox(story_id,status,reason_code)
                    VALUES (%s,'excluded','activation_baseline')""", (story,))
        return story

    def run_check(self, story, submit=False):
        return live.run(story, self.posts[story]["id"], submit)

    def ledger(self):
        with connect() as db:
            return db.execute("""SELECT * FROM newsletter_events
                WHERE starts_with(event,'buffer_x_live_check_') ORDER BY id""").fetchall()

    def test_preview_is_database_read_only_and_exact_current_payload(self):
        story = self.baseline()
        before, state = self.row(story), self.state()
        original = live.latest
        def check_read_only(db, *args):
            self.assertEqual(db.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"], "on")
            return original(db, *args)
        with patch.object(live, "latest", side_effect=check_read_only):
            result = self.run_check(story)
        self.assertEqual(result["status"], "preview")
        self.assertEqual(result["payload"], b.post_payload(self.posts[story], "x-one"))
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.row(story), before)
        self.assertEqual(self.state(), state)
        self.assertEqual(self.creates, [])
        self.assertTrue(any(r.url.host == "news.test" for r in self.requests))
        self.assertTrue(any(b"channels(" in r.content for r in self.requests if r.url.host == "api.buffer.com"))

    def test_barrier_committed_before_create_and_normal_baseline_untouched(self):
        story = self.baseline()
        before, state = self.row(story), self.state()
        preview = self.run_check(story)
        observed = []
        self.on_create = lambda: observed.extend(self.ledger())
        result = self.run_check(story, True)
        self.assertEqual(result["status"], "sending")
        self.assertEqual(result["request_id"], preview["request_id"])
        UUID(result["request_id"])
        self.assertEqual(len(observed), 1)
        barrier = json.loads(observed[0]["detail"])
        self.assertEqual(observed[0]["event"], live.BARRIER)
        self.assertEqual(barrier["authorization"], "SehaRadar-h3u")
        self.assertEqual(barrier["payload"], self.creates[0])
        self.assertEqual(barrier["job_id"], observed[0]["job_id"])
        self.assertEqual(self.row(story), before)
        self.assertEqual(self.state(), state)
        self.assertFalse(b.process_buffer_x())
        self.assertEqual(len(self.creates), 1)

    def test_existing_barrier_no_submit_only_reads_and_submit_appends_readback(self):
        story = self.baseline()
        self.run_check(story, True)
        before = self.ledger()
        self.posts[story].update(title="Later edit", status="draft")
        self.failure = "ghost"  # Reconciliation must not depend on current Ghost.
        result = self.run_check(story)
        self.assertEqual(result["status"], "sent")
        self.assertEqual(result["externalLink"], "https://x.com/news/status/123")
        self.assertEqual(self.ledger(), before)
        self.run_check(story, True)
        self.assertEqual(self.ledger()[-1]["event"], live.READBACK)
        self.assertEqual(len(self.creates), 1)

    def test_unknown_rejected_and_malformed_creates_never_repeat_or_leak(self):
        story = self.baseline()
        self.failure = "create_timeout"
        self.assertEqual(self.run_check(story, True)["status"], "held")
        before = self.ledger()
        self.failure = None
        for submit in (False, True, True):
            self.assertEqual(self.run_check(story, submit)["reason"], "create_outcome_unknown")
        self.assertEqual(self.ledger(), before)
        self.assertNotIn(fixtures.SECRET, str(before))
        self.assertEqual(len(self.creates), 1)

    def test_explicit_rejection_is_terminal(self):
        story = self.baseline()
        self.failure = "create_rejected"
        self.run_check(story, True)
        self.failure = None
        self.assertEqual(self.run_check(story, True)["status"], "held")
        self.assertNotIn(fixtures.SECRET, str(self.ledger()))
        self.assertEqual(len(self.creates), 1)

    def test_graphql_malformed_create_is_terminal(self):
        story = self.baseline()
        self.failure = "create_invalid"
        self.assertEqual(self.run_check(story, True)["status"], "held")
        self.failure = None
        self.assertEqual(self.run_check(story, True)["status"], "held")
        self.assertEqual(len(self.creates), 1)
        self.assertNotIn(fixtures.SECRET, str(self.ledger()))

    def test_valid_id_saved_before_malformed_status_or_link_validation(self):
        story = self.baseline()
        self.create_status = "unknown"
        self.assertEqual(self.run_check(story, True)["status"], "held")
        self.assertEqual(json.loads(self.ledger()[1]["detail"])["buffer_post_id"], "buffer-one")
        self.assertEqual(self.run_check(story, True)["status"], "sent")
        self.assertEqual(len(self.creates), 1)

    def test_secret_bearing_result_link_is_not_persisted_but_id_is(self):
        story = self.baseline()
        original = b.graphql
        def invalid_link(client, query, variables=None):
            result = original(client, query, variables)
            if query == b.CREATE_POST:
                result["createPost"]["post"]["externalLink"] = "https://x.com/post?key=" + fixtures.SECRET
            return result
        with patch.object(b, "graphql", side_effect=invalid_link):
            self.assertEqual(self.run_check(story, True)["status"], "held")
        self.assertNotIn(fixtures.SECRET, str(self.ledger()))
        self.assertEqual(json.loads(self.ledger()[1]["detail"])["buffer_post_id"], "buffer-one")
        self.assertEqual(self.run_check(story, True)["status"], "sent")
        self.assertEqual(len(self.creates), 1)

    def test_success_without_id_stays_unknown_and_never_creates_again(self):
        story = self.baseline()
        original = b.graphql
        def missing_id(client, query, variables=None):
            result = original(client, query, variables)
            if query == b.CREATE_POST:
                del result["createPost"]["post"]["id"]
            return result
        with patch.object(b, "graphql", side_effect=missing_id):
            self.assertEqual(self.run_check(story, True)["status"], "held")
        self.assertEqual(self.run_check(story, True)["reason"], "create_outcome_unknown")
        self.assertEqual(len(self.creates), 1)

    def test_result_commit_failure_leaves_barrier_and_never_resends(self):
        story = self.baseline()
        original = live.append
        def fail_result(db, job, event, detail):
            if event == live.RESULT:
                raise RuntimeError("simulated process death")
            return original(db, job, event, detail)
        with patch.object(live, "append", side_effect=fail_result), self.assertRaises(RuntimeError):
            self.run_check(story, True)
        self.assertEqual(len(self.ledger()), 1)
        self.assertEqual(self.run_check(story, True)["status"], "held")
        self.assertEqual(len(self.creates), 1)

    def test_readback_mismatch_and_failure_are_held_without_resend(self):
        story = self.baseline()
        self.run_check(story, True)
        for changes in ({"id": "other"}, {"channelId": "other"}, {"text": "other"}, {"status": "invalid"}):
            self.read_override = changes
            with self.subTest(changes=changes):
                self.assertEqual(self.run_check(story, True)["status"], "held")
        self.failure = "read"
        self.assertEqual(self.run_check(story, True)["status"], "held")
        self.assertEqual(len(self.creates), 1)
        self.assertNotIn(fixtures.SECRET, str(self.ledger()))

    def test_latest_uses_actual_public_dates_and_deterministic_uuid_tie(self):
        first = self.baseline(published_at="2026-10-20T12:00:00Z")
        second = self.baseline(published_at="2026-10-20T12:00:00Z")
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET integration_id=%s WHERE story_id=%s",
                       (UUID(int=1), first))
            db.execute("UPDATE newsletter_publications SET integration_id=%s WHERE story_id=%s",
                       (UUID(int=2), second))
        for story, value in ((first, 1), (second, 2)):
            tag = "newsroom-" + str(UUID(int=value))
            self.posts[story]["tags"][0].update(slug=tag, name="#" + tag)
        with self.assertRaisesRegex(b.BufferError, "selected_article_not_latest"):
            self.run_check(first, True)
        self.assertEqual(self.run_check(second)["status"], "preview")
        self.posts[first]["published_at"] = "2026-10-21T12:00:00Z"
        with self.assertRaisesRegex(b.BufferError, "selected_article_not_latest"):
            self.run_check(second, True)
        self.assertEqual(self.creates, [])

    def test_weekly_private_scheduled_page_and_unmanaged_do_not_displace_latest(self):
        story = self.baseline(published_at="2026-10-20T12:00:00Z")
        for changes in ({"status": "draft"}, {"status": "scheduled"}, {"visibility": "members"}, {"type": "page"}):
            self.fixture(published_at="2026-10-21T12:00:00Z", **changes)
        weekly = self.fixture(published_at="2026-10-21T12:00:00Z")
        self.posts[weekly]["tags"].append({"id": uuid4().hex[:24], "name": "Weekly",
                                           "slug": "weekly-newsletter", "visibility": "public"})
        self.posts["unmanaged"] = {**self.posts[weekly], "id": uuid4().hex[:24], "tags": []}
        self.assertEqual(self.run_check(story)["status"], "preview")

    def test_changed_image_or_newer_publication_during_image_read_prevents_create(self):
        story = self.baseline()
        self.on_image = lambda: self.posts[story].update(title="Changed")
        with self.assertRaisesRegex(b.BufferError, "ghost_changed_before_create"):
            self.run_check(story, True)
        self.on_image = lambda: self.fixture(published_at="2099-01-01T00:00:00Z")
        with self.assertRaisesRegex(b.BufferError, "selected_article_not_latest"):
            self.run_check(story, True)
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.creates, [])

    def test_invalid_image_and_disconnected_channel_do_not_consume_authorization(self):
        story = self.baseline()
        for failure in ("image", "corrupt_image"):
            self.failure = failure
            with self.assertRaises(live.ServiceError):
                self.run_check(story, True)
        self.failure = None
        self.channels[0]["isDisconnected"] = True
        with self.assertRaisesRegex(b.BufferError, "x_channel_unavailable"):
            self.run_check(story, True)
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.creates, [])

    def test_disabled_or_redirected_channel_cannot_create(self):
        story = self.baseline()
        for env in ({"BUFFER_PUBLISHING_ENABLED": "false"}, {"BUFFER_X_CHANNEL_ID": "other"}):
            with patch.dict(os.environ, env), self.assertRaisesRegex(b.BufferError, "activation_unavailable"):
                self.run_check(story, True)
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.creates, [])

    def test_mapping_mismatch_delete_action_and_nonbaseline_rejected(self):
        story = self.baseline()
        with self.assertRaisesRegex(b.BufferError, "publication_mapping_invalid"):
            live.run(story, "a" * 24, True)
        with connect() as db:
            db.execute("UPDATE newsletter_buffer_x_outbox SET reason_code='before_activation' WHERE story_id=%s", (story,))
        with self.assertRaisesRegex(b.BufferError, "baseline_not_pristine"):
            self.run_check(story, True)
        with connect() as db:
            db.execute("UPDATE newsletter_buffer_x_outbox SET reason_code='activation_baseline' WHERE story_id=%s", (story,))
            event = db.execute("""INSERT INTO newsletter_feedback_events(story_id,label,snapshot)
                VALUES (%s,'ignore','{}') RETURNING id""", (story,)).fetchone()["id"]
            db.execute("""INSERT INTO newsletter_draft_actions(ghost_post_id,event_id,action,result)
                VALUES (%s,%s,'delete','{}')""", (self.posts[story]["id"], event))
        with self.assertRaisesRegex(b.BufferError, "ghost_deleted"):
            self.run_check(story, True)
        self.assertEqual(self.creates, [])

    def test_delete_accepted_during_image_read_prevents_barrier(self):
        story = self.baseline()
        def delete_action():
            with connect() as db:
                event = db.execute("""INSERT INTO newsletter_feedback_events(story_id,label,snapshot)
                    VALUES (%s,'ignore','{}') RETURNING id""", (story,)).fetchone()["id"]
                db.execute("""INSERT INTO newsletter_draft_actions(ghost_post_id,event_id,action,result)
                    VALUES (%s,%s,'delete','{}')""", (self.posts[story]["id"], event))
        self.on_image = delete_action
        with self.assertRaisesRegex(b.BufferError, "ghost_deleted"):
            self.run_check(story, True)
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.creates, [])

    def test_normal_payload_id_or_barrier_prevents_explicit_create(self):
        story = self.baseline()
        with connect() as db:
            db.execute("""UPDATE newsletter_buffer_x_outbox SET payload=%s,channel_id='x-one',
                ghost_post_id=%s,mutation_pending=true,buffer_post_id='already-known' WHERE story_id=%s""",
                (Jsonb(b.post_payload(self.posts[story], "x-one")), self.posts[story]["id"], story))
        with self.assertRaisesRegex(b.BufferError, "baseline_not_pristine"):
            self.run_check(story, True)
        self.assertEqual(self.creates, [])

    def test_other_normal_outbox_identity_prevents_duplicate(self):
        story = self.baseline()
        other = self.fixture(status="draft", published_at=None)
        with connect() as db:
            db.execute("""INSERT INTO newsletter_buffer_x_outbox
                (story_id,payload,channel_id,ghost_post_id,buffer_post_id)
                VALUES (%s,%s,'x-one',%s,'normal-existing')""",
                (other, Jsonb(b.post_payload(self.posts[story], "x-one")), self.posts[story]["id"]))
        with self.assertRaisesRegex(b.BufferError, "normal_buffer_identity_exists"):
            self.run_check(story, True)
        self.assertEqual(self.creates, [])

    def test_one_authorization_cannot_be_reused_for_new_latest_article(self):
        first = self.baseline()
        self.run_check(first, True)
        second = self.baseline()
        with self.assertRaisesRegex(b.BufferError, "one_shot_already_consumed"):
            self.run_check(second, True)
        self.assertEqual(len(self.creates), 1)

    def test_orphan_or_malformed_ledger_prevents_create(self):
        story = self.baseline()
        with connect() as db:
            job = db.execute("SELECT job_id FROM newsletter_stories WHERE id=%s", (story,)).fetchone()["job_id"]
            live.append(db, job, live.RESULT, {"buffer_post_id": "existing"})
        with self.assertRaisesRegex(b.BufferError, "ledger_barrier_invalid"):
            self.run_check(story, True)
        self.assertEqual(self.creates, [])

    def test_session_lock_serializes_helper_and_excludes_normal_worker(self):
        story = self.baseline()
        entered, release = threading.Event(), threading.Event()
        def block():
            entered.set()
            self.assertTrue(release.wait(10))
        self.on_create = block
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.run_check, story, True)
            try:
                self.assertTrue(entered.wait(10))
                self.assertFalse(b.process_buffer_x())
                second = pool.submit(self.run_check, story, True)
                self.assertFalse(second.done())
            finally:
                release.set()
            self.assertEqual(first.result(timeout=10)["status"], "sending")
            self.assertEqual(second.result(timeout=10)["status"], "sent")
        self.assertEqual(len(self.creates), 1)


class BufferLiveCheckCLITests(unittest.TestCase):
    def test_both_selection_arguments_required(self):
        for args in ([], ["--story-id", "1"], ["--ghost-id", "a" * 24]):
            with patch("sys.argv", ["live-check", *args]), patch("sys.stderr"), self.assertRaises(SystemExit) as error:
                live.main()
            self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
