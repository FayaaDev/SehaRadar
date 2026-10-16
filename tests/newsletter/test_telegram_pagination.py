"""Real PostgreSQL + FastAPI HTTP; Ghost HTTP is OFFLINE MockTransport only."""
import os
import unittest

import test_telegram_feedback as fixtures


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class TelegramPaginationTests(unittest.TestCase):
    # Reuse fixtures, NOT inheritance: never discover the parent's tests twice.
    setUp = fixtures.TelegramFeedbackTests.setUp
    drop_schema = fixtures.TelegramFeedbackTests.drop_schema
    story = fixtures.TelegramFeedbackTests.story
    label = fixtures.TelegramFeedbackTests.label
    ghost = fixtures.TelegramFeedbackTests.ghost
    managed = fixtures.TelegramFeedbackTests.managed
    chat_id = fixtures.TelegramFeedbackTests.chat_id
    post_id = fixtures.TelegramFeedbackTests.post_id

    def test_page_two_reports_full_pending_count_and_keeps_legacy_shape(self):
        ids = [f"{i:024x}" for i in range(1, 24)]
        for post in ids:
            self.managed(post)
        legacy = self.bot.get("/api/telegram/drafts?limit=5")
        self.assertEqual(set(legacy.json()), {"drafts"})
        self.assertEqual(len(legacy.json()["drafts"]), 5)
        response = self.bot.get("/api/telegram/drafts?limit=5&page=2")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        result = response.json()
        self.assertEqual({k: v for k, v in result.items() if k != "drafts"},
                         {"total": 23, "page": 2, "pages": 5, "page_size": 5, "has_more": True})
        self.assertEqual([p["ghost_post_id"] for p in result["drafts"]], ids[5:10])
        self.assertTrue(self.calls)
        self.assertTrue(all(c.method == "GET" for c in self.calls))

    def test_exclusions_before_count_and_slice_without_database_or_ghost_mutations(self):
        from newsletter.db import connect
        from newsletter import draft_actions
        from newsletter.feedback import SEMANTICS_VERSION, write_feedback
        ids = [f"{i:024x}" for i in range(1, 31)]
        stories = [self.managed(post) for post in ids]
        with connect() as db:
            for index, label in ((0, "like"), (1, "ignore"), (2, "like"), (2, "clear")):
                write_feedback(db, stories[index]["id"], label, semantics_version=SEMANTICS_VERSION)
        # Latest clear IS eligible; historical non-coverage labels are not current votes.
        self.posts[3]["status"] = "published"
        self.posts[4]["type"] = "page"
        self.post_types[ids[5]] = "page"
        self.posts[:] = [p for p in self.posts if p["id"] != ids[6]]
        self.posts.append({"id": "f" * 24, "status": "draft", "html": "unmanaged"})
        with connect() as db:
            event = write_feedback(db, stories[7]["id"], "clear")
            draft_actions.persist_intent(db, ids[7], event["event_id"], "delete")
            db.execute("""INSERT INTO newsletter_telegram_publications
                (ghost_post_id,callback_id,telegram_user_id,telegram_chat_id,message_id)
                VALUES (%s,'old-publish',123,%s,456)""", (ids[8], self.chat_id))
            tables = ("newsletter_feedback_events", "newsletter_draft_actions",
                      "newsletter_telegram_publications", "newsletter_publications")
            before = {t: db.execute(f"SELECT * FROM {t}").fetchall() for t in tables}
        eligible = [ids[2], *ids[9:]]
        seen = []
        for page in range(1, 6):
            response = self.bot.get(f"/api/telegram/drafts?limit=5&page={page}")
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            self.assertEqual(data["total"], len(eligible))
            self.assertEqual(data["pages"], 5)
            self.assertEqual(data["has_more"], page < 5)
            seen.extend(p["ghost_post_id"] for p in data["drafts"])
        self.assertEqual(seen, eligible)
        self.assertEqual(len(seen), len(set(seen)))
        self.assertTrue(all(c.method == "GET" for c in self.calls))
        with connect() as db:
            self.assertEqual({t: db.execute(f"SELECT * FROM {t}").fetchall() for t in tables}, before)

    def test_zero_one_twenty_totals_and_out_of_range_not_clamped(self):
        for total in (0, 1, 20, 21):
            if total:
                start = len(self.posts) + 1
                for i in range(start, total + 1):
                    self.managed(f"{i:024x}")
            for page in (1, 2, 999):
                data = self.bot.get(f"/api/telegram/drafts?limit=20&page={page}").json()
                self.assertEqual(data["total"], total)
                self.assertEqual(data["page"], page)
                self.assertEqual(data["pages"], max(1, (total + 19) // 20))
                self.assertEqual(data["has_more"], page * 20 < total)
                self.assertEqual(len(data["drafts"]), min(20, max(0, total - (page - 1) * 20)))

    def test_invalid_page_and_limits_auth_and_ghost_errors(self):
        for query in ("page=0", "page=-1", "page=x", "page=", "page=1.5",
                      "page=true", "limit=0&page=1", "limit=21&page=1"):
            self.assertEqual(self.bot.get("/api/telegram/drafts?" + query).status_code, 422, query)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.api.get("/api/telegram/drafts?page=1").status_code, 401)
        for failure in ("timeout", "http", "invalid"):
            self.failure = failure
            response = self.bot.get("/api/telegram/drafts?page=1")
            self.assertEqual(response.status_code, 502, response.text)
            self.assertNotIn("private-provider-secret", response.text)

    def test_paginated_listing_uses_one_database_snapshot_during_concurrent_feedback(self):
        from unittest.mock import patch
        from newsletter import telegram_feedback as telegram
        from newsletter.db import connect
        from newsletter.feedback import SEMANTICS_VERSION, write_feedback
        self.managed(f"{1:024x}")
        second = self.managed(f"{2:024x}")
        original = telegram.current_feedback
        changed = False
        def concurrent_feedback(db, story_id):
            nonlocal changed
            if not changed:
                changed = True
                with connect() as writer:
                    write_feedback(writer, second["id"], "like", semantics_version=SEMANTICS_VERSION)
            return original(db, story_id)
        with patch.object(telegram, "current_feedback", side_effect=concurrent_feedback):
            response = self.bot.get("/api/telegram/drafts?limit=1&page=1")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(changed)
        self.assertEqual(response.json()["total"], 2, "Count must use the same snapshot as eligibility mappings")
        self.assertTrue(response.json()["has_more"])
        with connect() as db:
            self.assertEqual(original(db, second["id"])["label"], "like")
        # A new request sees the newly committed vote, not a frozen cross-page queue.
        self.assertEqual(self.bot.get("/api/telegram/drafts?limit=1&page=1").json()["total"], 1)

    def test_native_pagination_reads_actual_fastapi_and_postgresql_end_to_end(self):
        import asyncio
        import tempfile
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        import test_hermes_voting as native
        from newsletter.db import connect
        from newsletter.feedback import SEMANTICS_VERSION, write_feedback

        ids = [f"{i:024x}" for i in range(1, 25)]
        stories = [self.managed(post) for post in ids]
        with connect() as db:
            write_feedback(db, stories[0]["id"], "like", semantics_version=SEMANTICS_VERSION)
            write_feedback(db, stories[1]["id"], "ignore", semantics_version=SEMANTICS_VERSION)
            before = db.execute("SELECT * FROM newsletter_feedback_events ORDER BY id").fetchall()
        read_responses, sent = [], []

        async def request(method, path, payload=None):
            self.assertEqual(method, "GET")
            self.assertIsNone(payload)
            response = self.bot.get(path)  # Actual route, SQL joins + feedback lookups.
            self.assertEqual(response.status_code, 200, response.text)
            read_responses.append(response.json())
            return response.json()

        async def reply(text, **kwargs):
            message = NS(message_id=100 + len(sent), chat=NS(id=self.chat_id),
                         from_user=NS(id=987, is_bot=True), sender_chat=None, text=text,
                         edit_reply_markup=AsyncMock(), reply_text=AsyncMock(side_effect=reply))
            sent.append(message)
            return message

        async def exercise(home):
            voting = native.plugin.Voting(home, "https://example.test", request, native.Button, native.Markup)
            actor = NS(id=321, is_bot=False)
            context = NS(bot=NS(id=987, get_chat_member=AsyncMock(return_value=NS(status="member"))), args=[])
            message = NS(chat=NS(id=self.chat_id), sender_chat=None, reply_text=AsyncMock(side_effect=reply))
            update = NS(callback_query=None, effective_message=message, effective_user=actor)
            await voting.command(update, context)
            summary = sent[0]
            self.assertIn("الإجمالي المعلّق: 22", summary.text)
            markup = summary.edit_reply_markup.call_args.kwargs["reply_markup"]
            query = NS(id="navigation-1", data="", message=summary, from_user=actor,
                       answer=AsyncMock(), edit_message_text=AsyncMock())
            update.callback_query = query
            for page in range(2, 6):
                query.data = markup.inline_keyboard[0][-1].callback_data
                query.id = f"navigation-{page}"
                await voting.callback(update, context)
                self.assertIn(f"{page}/5", query.edit_message_text.call_args.args[0])
                markup = query.edit_message_text.call_args.kwargs["reply_markup"]
            self.assertEqual([b.text for b in markup.inline_keyboard[0]], ["→ السابق"])
            seen = [p["ghost_post_id"] for data in read_responses for p in data["drafts"]]
            self.assertEqual(seen, ids[2:])
            self.assertTrue(all(data["total"] == 22 for data in read_responses))

        with tempfile.TemporaryDirectory() as home:
            asyncio.run(exercise(home))
        self.assertTrue(all(c.method == "GET" for c in self.calls))
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_feedback_events ORDER BY id").fetchall(), before)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_draft_actions").fetchone()["n"], 0)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_telegram_publications").fetchone()["n"], 0)
        print("E2E: real FastAPI HTTP/TestClient + PostgreSQL; Ghost HTTP OFFLINE MockTransport; "
              f"{len(read_responses)} pages, total=22, 22 distinct eligible cards; GET-only, no vote/action writes")
