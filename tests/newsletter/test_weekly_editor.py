"""Run in isolated Docker smoke with TEST_DATABASE_URL; no worker is needed."""

import copy
import json
import os
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from newsletter import digest, weekly_editor as editor
from newsletter.app import app
from newsletter.db import connect, initialize
from newsletter.publication import request


REAL_CLIENT = httpx.Client
POST_ID = "a" * 24
HTML = ('<h2>Header</h2><p>Saved <strong>edited</strong> introduction.</p>'
        '<table><tbody><tr><td>37 cases</td></tr></tbody></table>'
        '<h3>Support</h3><p><a href="https://example.test/source">Source</a></p>'
        '<figure><img src="https://example.test/photo.png" alt="Photo"></figure>')


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "isolated PostgreSQL required")
class WeeklyEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "weekly_editor_" + uuid4().hex
        cls.env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PGOPTIONS": "-c search_path=" + cls.schema,
            "GHOST_API_URL": "http://ghost:2368", "GHOST_PUBLIC_URL": "http://localhost:19080",
            "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64,
            "GHOST_PUBLISHING_ENABLED": "true", "APP_TOKEN": "smoke-token", "EPINEWS_REQUIRE_AUTH": "true"})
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
        self.identity = uuid4()
        self.calls = []
        self.failure = None
        self.remote = {"id": POST_ID, "type": "post", "title": "Weekly draft", "status": "draft",
            "html": HTML, "lexical": json.dumps({"root": {"children": [{"type": "html", "html": HTML}]}}),
            "updated_at": "2026-11-01T00:00:00.000Z", "url": "http://localhost:19080/fixture/",
            "tags": [{"id": "b" * 24, "name": "#newsroom-" + str(self.identity),
                      "slug": "newsroom-" + str(self.identity), "visibility": "internal"}]}
        with connect() as db:
            db.execute("TRUNCATE newsletter_digests RESTART IDENTITY CASCADE")
            db.execute("""INSERT INTO newsletter_digests(week_start,epi_year,epi_week,epi_system,integration_id,
                ghost_id,status,selection_inputs,html,managed_html) VALUES (%s,2026,44,'mmwr',%s,%s,'delivered',%s,%s,%s)""",
                (date(2026, 10, 25), self.identity, POST_ID,
                 Jsonb({"policy_version": digest.SELECTION_POLICY, "stories": []}), HTML, "original marker"))

    def row(self):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_digests").fetchone()

    def respond(self, req):
        self.calls.append(req)
        headers = {"Date": "Sun, 08 Nov 2026 12:00:00 GMT"}
        if req.method == "PUT":
            self.assertEqual(self.row()["selection_inputs"]["weekly_editor"]["state"], "pending")
            payload = json.loads(req.content)["posts"][0]
            self.assertEqual(set(payload), {"html", "updated_at"})
            self.assertEqual(req.url.params["source"], "html")
            if self.failure == "reject":
                return httpx.Response(409, headers=headers, json={})
            if self.failure != "lost-before":
                self.remote["lexical"] = json.dumps({"root": {"children": [
                    {"type": "heading", "children": [{"type": "text", "text": "Header"}]}]}})
                self.remote["updated_at"] = "2026-11-08T11:00:00.000Z"
            if self.failure in ("lost-before", "lost-after"):
                raise httpx.ReadTimeout("fixture timeout")
        return httpx.Response(200, headers=headers, json={"posts": [copy.deepcopy(self.remote)]})

    def transport(self):
        return patch.object(editor.httpx, "Client", side_effect=lambda **kw: REAL_CLIENT(
            transport=httpx.MockTransport(self.respond), **kw))

    def take(self):
        return editor.weekly_editor(POST_ID, editor.TakeoverInput(action="takeover", updated_at="2026-11-01T00:00:00.000Z"))

    def test_routes_auth_and_metadata(self):
        with TestClient(app) as client:
            path = "/api/ghost/posts/" + POST_ID + "/weekly-editor"
            for method in (client.get, client.post):
                self.assertEqual(method(path).status_code, 401)
            headers = {"Authorization": "Bearer smoke-token"}
            for data in ({"action": "publish", "updated_at": "x"}, {"action": "takeover", "updated_at": 3},
                         {"action": "takeover", "updated_at": "x", "status": "published"}):
                self.assertEqual(client.post(path, headers=headers, json=data).status_code, 422)
            with self.transport():
                result = client.get(path, headers=headers)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.headers["cache-control"], "private, no-store")
            self.assertTrue(result.json()["convertible"])
            self.assertNotIn("html", result.json())
            with self.transport():
                converted = client.post(path, headers=headers, json={"action": "takeover", "updated_at": self.remote["updated_at"]})
            self.assertEqual(converted.status_code, 200)
            self.assertEqual(converted.json()["mode"], "manual")
            with patch.dict(os.environ, {"APP_TOKEN": "", "EPINEWS_REQUIRE_AUTH": "false"}):
                self.assertEqual(client.get(path).status_code, 503)

    def test_get_is_read_only_and_full_saved_content_is_imported(self):
        before = self.row()
        with self.transport():
            self.assertEqual(editor.weekly_editor(POST_ID)["mode"], "automatic")
            self.assertEqual(self.row(), before)
            self.assertEqual(self.take()["mode"], "manual")
        sent = json.loads(next(r.content for r in self.calls if r.method == "PUT"))["posts"][0]["html"]
        self.assertIn("Saved <strong>edited</strong>", sent)
        self.assertIn('<!--kg-card-begin: html--><table>', sent)
        self.assertIn('<a href="https://example.test/source">', sent)
        self.assertIn('src="https://example.test/photo.png"', sent)
        self.assertEqual(self.remote["status"], "draft")
        self.assertEqual(self.row()["selection_inputs"]["weekly_editor"]["state"], "converted")

    def test_definite_and_uncertain_never_resend(self):
        for failure, mode in (("reject", "uncertain"), ("lost-before", "uncertain"), ("lost-after", "manual")):
            with self.subTest(failure=failure):
                self.setUp()
                self.failure = failure
                with self.transport():
                    self.assertEqual(self.take()["mode"], mode)
                    self.assertEqual(self.take()["mode"], mode)
                    self.assertEqual(editor.weekly_editor(POST_ID)["mode"], mode)
                self.assertEqual(sum(req.method == "PUT" for req in self.calls), 1)
                row = self.row()
                with connect() as db, patch.object(digest, "lookup", side_effect=AssertionError("must freeze before lookup")), \
                        patch.object(digest, "generate_digest", side_effect=AssertionError("must not generate")):
                    digest.refresh_digest(db, row)
                    result = digest.build_digest(date(2026, 11, 1), system="mmwr")
                    self.assertEqual(result["id"], row["id"])

    def test_identity_draft_version_pending_and_mixed_documents_are_rejected(self):
        cases = ({"status": "published"}, {"status": "scheduled"}, {"type": "page"},
                 {"id": "c" * 24}, {"tags": []}, {"updated_at": "2026-11-02T00:00:00.000Z"},
                 {"lexical": json.dumps({"root": {"children": [{"type": "html", "html": HTML}, {"type": "paragraph"}]}})})
        for changes in cases:
            with self.subTest(changes=changes):
                self.setUp()
                self.remote.update(changes)
                with self.transport(), self.assertRaises(editor.HTTPException):
                    self.take()
                self.assertFalse(any(r.method == "PUT" for r in self.calls))
                self.assertNotIn("weekly_editor", self.row()["selection_inputs"])
        for update in ("pending_update='{}'::jsonb", "mutation_pending=true", "first_published_at=now()"):
            self.setUp()
            with connect() as db:
                db.execute("UPDATE newsletter_digests SET " + update)
            with self.transport(), self.assertRaises(editor.HTTPException):
                self.take()
            self.assertFalse(any(r.method == "PUT" for r in self.calls))

    def test_lock_conflict_does_not_read_or_write_ghost(self):
        with connect() as db:
            db.execute("SELECT pg_advisory_lock(710305)")
            try:
                with self.transport(), self.assertRaises(editor.HTTPException) as error:
                    self.take()
                self.assertEqual(error.exception.status_code, 409)
                self.assertEqual(self.calls, [])
            finally:
                db.execute("SELECT pg_advisory_unlock(710305)")

    def test_version_clock_and_failed_readback_do_not_allow_second_write(self):
        with self.transport(), patch.object(editor, "parsedate_to_datetime", return_value=None), \
                self.assertRaises(editor.HTTPException):
            self.take()
        self.assertNotIn("weekly_editor", self.row()["selection_inputs"])
        original = self.respond

        def unavailable_after_write(req):
            if req.method == "GET" and any(call.method == "PUT" for call in self.calls):
                raise httpx.ReadTimeout("read unavailable")
            return original(req)

        self.failure = "lost-before"
        with patch.object(editor.httpx, "Client", side_effect=lambda **kw: REAL_CLIENT(
                transport=httpx.MockTransport(unavailable_after_write), **kw)):
            self.assertEqual(self.take()["mode"], "uncertain")
        with self.transport():
            self.assertEqual(self.take()["mode"], "uncertain")
        self.assertEqual(sum(req.method == "PUT" for req in self.calls), 1)

    def test_table_wrapping_keeps_exact_nested_bytes(self):
        source = '<TABLE class="x">\n<tr><td><table><tr><td>x</td></tr></table></td></tr></TABLE >'
        self.remote["lexical"] = json.dumps({"root": {"children": [{"type": "html", "html": source}]}})
        converted = editor.conversion_html(self.remote)
        self.assertIn("<!--kg-card-begin: html-->" + source + "<!--kg-card-end: html-->", converted)

    def test_readback_must_match_saved_semantics_and_not_retain_original_card(self):
        self.failure = "lost-before"
        with self.transport():
            self.take()
            original = self.remote["lexical"]
            self.remote["lexical"] = json.dumps({"root": {"children": [
                {"type": "paragraph"}, {"type": "html", "html": HTML}]}})
            self.assertEqual(self.take()["mode"], "uncertain")
            self.remote["lexical"] = json.dumps({"root": {"children": [{"type": "paragraph"}]}})
            self.remote["html"] = HTML.replace("37 cases", "38 cases")
            self.assertEqual(self.take()["mode"], "uncertain")
            self.remote["html"] = HTML.replace("https://example.test/source", "https://example.test/other")
            self.assertEqual(self.take()["mode"], "uncertain")
            self.remote["html"] = HTML
            self.assertEqual(self.take()["mode"], "manual")
            self.remote["lexical"] = original
            self.remote["html"] = "<p>Later human edits</p>"
            self.assertEqual(self.take()["mode"], "manual")
        self.assertEqual(sum(req.method == "PUT" for req in self.calls), 1)

    def test_get_confirmation_is_durable_before_later_native_edits(self):
        self.failure = "lost-before"
        with self.transport():
            self.assertEqual(self.take()["mode"], "uncertain")
            self.remote["lexical"] = json.dumps({"root": {"children": [{"type": "paragraph"}]}})
            writes = sum(req.method == "PUT" for req in self.calls)
            self.assertEqual(editor.weekly_editor(POST_ID)["mode"], "manual")
            self.assertEqual(self.row()["selection_inputs"]["weekly_editor"]["state"], "converted")
            self.remote["html"] = "<p>Later native human edit</p>"
            self.assertEqual(editor.weekly_editor(POST_ID)["mode"], "manual")
        self.assertEqual(sum(req.method == "PUT" for req in self.calls), writes)

    def test_get_reconciliation_requires_lock_and_rechecks_fresh_state(self):
        self.failure = "lost-before"
        with self.transport():
            self.take()
            self.remote["lexical"] = json.dumps({"root": {"children": [{"type": "paragraph"}]}})
            before = self.row()
            with connect() as db:
                db.execute("SELECT pg_advisory_lock(710305)")
                try:
                    with self.assertRaises(editor.HTTPException) as error:
                        editor.weekly_editor(POST_ID)
                    self.assertEqual(error.exception.status_code, 409)
                    self.assertEqual(self.row(), before)
                finally:
                    db.execute("SELECT pg_advisory_unlock(710305)")
            original = editor.read_post
            reads = []

            def concurrent_update(client, row):
                post = original(client, row)
                reads.append(post)
                if len(reads) == 1:
                    with connect() as db:
                        db.execute("SELECT pg_advisory_lock(710305)")
                        inputs = {**row["selection_inputs"], "concurrent_note": "preserved",
                                  "weekly_editor": {**row["selection_inputs"]["weekly_editor"], "fingerprint": "newer fingerprint"}}
                        db.execute("UPDATE newsletter_digests SET selection_inputs=%s", (Jsonb(inputs),))
                        db.execute("SELECT pg_advisory_unlock(710305)")
                return post

            with patch.object(editor, "read_post", side_effect=concurrent_update), patch.object(editor, "save") as save:
                self.assertEqual(editor.weekly_editor(POST_ID)["mode"], "uncertain")
                self.assertEqual(len(reads), 2)
                save.assert_not_called()
            self.assertEqual(self.row()["selection_inputs"]["concurrent_note"], "preserved")
            self.assertEqual(self.row()["selection_inputs"]["weekly_editor"]["state"], "pending")
        self.assertEqual(sum(req.method == "PUT" for req in self.calls), 1)

    def test_get_reconciliation_rechecks_ghost_before_confirming(self):
        self.failure = "lost-before"
        with self.transport():
            self.take()
            self.remote["lexical"] = json.dumps({"root": {"children": [{"type": "paragraph"}]}})
            original = editor.read_post
            reads = []

            def concurrent_edit(client, row):
                post = original(client, row)
                reads.append(post)
                if len(reads) == 1:
                    self.remote["html"] = "<p>Changed before lock</p>"
                return post

            with patch.object(editor, "read_post", side_effect=concurrent_edit), patch.object(editor, "save") as save:
                self.assertEqual(editor.weekly_editor(POST_ID)["mode"], "uncertain")
                self.assertEqual(len(reads), 2)
                save.assert_not_called()
        self.assertEqual(sum(req.method == "PUT" for req in self.calls), 1)

    @unittest.skipUnless(Path("/home/epinews/ghost-smoke.json").exists(), "real smoke Ghost required")
    def test_real_ghost_importer_and_readback(self):
        key = json.loads(Path("/home/epinews/ghost-smoke.json").read_text())["key"]
        stories = [{"id": 1, "headline": "خبر أسبوعي محفوظ", "body": "سجلت الجهات 37 حالة.\n\nفقرة ثانية.",
                    "source_url": "https://example.test/source", "news_date": "2026-10-28"}]
        model = digest.DigestInput(intro="مقدمة النشرة المحفوظة.", top_story_ids=[1],
            outbreaks=[{"story_id": 1, "disease": "مرض", "place": "مكان", "figure": "37 حالة"}])
        _, generated = digest.render_digest(stories, model, date(2026, 11, 1),
                                             digest.reporting_week(date(2026, 11, 1)), "mmwr")
        saved_html = generated + HTML
        with patch.dict(os.environ, {"GHOST_ADMIN_API_KEY": key}), REAL_CLIENT(timeout=30) as client:
            post = request(client, "POST", "", params={"formats": "html,lexical", "include": "tags"}, json={"posts": [{
                "title": "Disposable weekly editor acceptance", "status": "draft",
                "lexical": json.dumps({"root": {"type": "root", "version": 1, "direction": None,
                    "format": "", "indent": 0, "children": [{"type": "html", "version": 1, "html": saved_html}]}}),
                "tags": [{"name": "#newsroom-" + str(self.identity), "slug": "newsroom-" + str(self.identity)}]}]})[0]
            try:
                with connect() as db:
                    db.execute("UPDATE newsletter_digests SET ghost_id=%s", (post["id"],))
                # Wait for Ghost's second-resolution concurrency guard without touching the draft.
                import time
                time.sleep(1.1)
                result = editor.weekly_editor(post["id"], editor.TakeoverInput(action="takeover", updated_at=post["updated_at"]))
                saved = request(client, "GET", post["id"] + "/", params={"formats": "html,lexical", "include": "tags"})[0]
                self.assertEqual(result["mode"], "manual", {"state": self.row()["selection_inputs"].get("weekly_editor"), "lexical": saved["lexical"]})
                self.assertEqual(saved["status"], "draft")
                self.assertIsNone(saved["published_at"])
                self.assertEqual(saved["title"], post["title"])
                self.assertEqual(saved["tags"], post["tags"])
                nodes = json.loads(saved["lexical"])["root"]["children"]
                self.assertIn("extended-heading", [node["type"] for node in nodes])
                self.assertIn("paragraph", [node["type"] for node in nodes])
                self.assertTrue(any(n["type"] == "html" and "<table>" in n["html"] for n in nodes))
                self.assertIn("https://example.test/source", saved["lexical"])
                self.assertIn("https://example.test/photo.png", saved["lexical"])
                for heading in ("جميع أخبار الأسبوع", "معلومة طبية", "نصيحة موسمية", "في مثل هذا الاسبوع"):
                    self.assertIn(heading, saved["lexical"])
                self.assertNotIn("data-epinews-weekly-editor", saved["lexical"])
                self.assertEqual(editor.weekly_editor(post["id"])["mode"], "manual")
            finally:
                request(client, "DELETE", post["id"] + "/")
                for tag in post["tags"]:
                    request(client, "DELETE", tag["id"] + "/", resource="tags")
            page = request(client, "POST", "", resource="pages", json={"pages": [{
                "title": "Disposable page identity rejection", "status": "draft"}]})[0]
            try:
                with connect() as db:
                    db.execute("UPDATE newsletter_digests SET ghost_id=%s", (page["id"],))
                with self.assertRaises(editor.HTTPException) as error:
                    editor.weekly_editor(page["id"])
                self.assertEqual(error.exception.status_code, 502)
            finally:
                request(client, "DELETE", page["id"] + "/", resource="pages")
