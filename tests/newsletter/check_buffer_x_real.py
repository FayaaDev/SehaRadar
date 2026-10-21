"""Real isolated-smoke Ghost/SQL; only Buffer HTTP and source/model are synthetic.

Run explicitly, never via unittest discovery. --prepare-persistence retains this
run's schema/posts and a credential-free snapshot beside ghost_smoke.STATE.
--verify-persistence compares it after coordinator-managed service recreation.
"""

import argparse
import hashlib
import json
import os
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from psycopg import sql

from fixture import PNG
from ghost_smoke import STATE
from newsletter import buffer_x as buffer, publication
from newsletter.db import connect, initialize
from test_fast_track import FastTrackTests


EVIDENCE = STATE.with_name("buffer-x-real.json")
TABLES = ("newsletter_jobs", "newsletter_stories", "newsletter_publications",
          "newsletter_buffer_x_state", "newsletter_buffer_x_outbox",
          "newsletter_draft_actions", "newsletter_feedback_events")


class BufferXReal(unittest.TestCase):
    # Reuse only fixture helpers, without inheriting the mocked-Ghost test suite.
    payload = FastTrackTests.payload
    path = FastTrackTests.path
    submit = FastTrackTests.submit
    generate = FastTrackTests.generate
    prepare_persistence = False

    def drop_schema(self):
        if not self.retained:
            FastTrackTests.drop_schema(self)

    def setUp(self):
        self.retained = False
        self.assertEqual(urlsplit(os.environ["TEST_DATABASE_URL"]).hostname, "database")
        self.assertEqual(urlsplit(os.environ["TEST_DATABASE_URL"]).path, "/epinews")
        FastTrackTests.setUp(self)
        env = patch.dict(os.environ, {
            "GHOST_API_URL": "http://ghost:2368",
            "GHOST_PUBLIC_URL": os.environ.get("SMOKE_GHOST_ORIGIN", "http://localhost:19081"),
            "GHOST_ADMIN_API_KEY": json.loads(STATE.read_text())["key"],
            "GHOST_PUBLISHING_ENABLED": "true", "EPINEWS_REQUIRE_AUTH": "true",
            "BUFFER_PUBLISHING_ENABLED": "true", "BUFFER_API_KEY": "synthetic-buffer-only",
            "BUFFER_X_CHANNEL_ID": "", "HTTP_PROXY": "", "HTTPS_PROXY": "", "ALL_PROXY": "",
        })
        env.start()
        self.addCleanup(env.stop)
        self.origin = urlsplit(os.environ["GHOST_PUBLIC_URL"])
        self.creates = []
        self.remote = {}
        self.failure = None
        self.channels = 0
        self.media = []
        self.identities = []
        real = httpx.HTTPTransport.handle_request

        def transport(instance, request):
            if request.url.host == "api.buffer.com":
                return self.buffer_http(request)
            if (request.url.host, request.url.port) == (self.origin.hostname, self.origin.port):
                self.assertEqual(request.method, "GET")
                self.assertTrue(request.url.path.startswith("/content/images/"))
                self.assertNotIn("authorization", request.headers)
                original = str(request.url)
                # Route canonical media internally, retaining actual Ghost bytes.
                request = httpx.Request("GET", request.url.copy_with(host="ghost", port=2368),
                                        headers={"Host": self.origin.netloc})
                response = real(instance, request)
                response.read()
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content, PNG)
                self.media.append((original, hashlib.sha256(response.content).hexdigest()))
                return response
            self.assertEqual((request.url.scheme, request.url.host, request.url.port),
                             ("http", "ghost", 2368), "Unexpected outbound HTTP denied")
            return real(instance, request)

        guard = patch.object(httpx.HTTPTransport, "handle_request", transport)
        guard.start()
        self.addCleanup(guard.stop)
        self.client = httpx.Client(timeout=30, trust_env=False)
        self.addCleanup(self.client.close)
        self.addCleanup(self.cleanup_posts)

    def buffer_http(self, request):
        self.assertEqual(str(request.url), buffer.API_URL)
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.headers["Authorization"], "Bearer synthetic-buffer-only")
        body = json.loads(request.content)
        query = body["query"]
        if "createPost" in query:
            payload = body["variables"]["input"]
            self.creates.append(payload)
            if self.failure == "create":
                raise httpx.ReadTimeout("synthetic-buffer-only", request=request)
            post_id = "buffer-" + str(len(self.creates))
            self.remote[post_id] = {"id": post_id, "status": "sent", "text": payload["text"],
                "channelId": payload["channelId"], "externalLink": "https://x.com/smoke/status/" + str(len(self.creates))}
            data = {"createPost": {"__typename": "PostActionSuccess", "post": {
                "id": post_id, "status": "sending", "externalLink": None}}}
        elif "BufferXPost" in query:
            if self.failure == "read":
                raise httpx.ReadTimeout("synthetic-buffer-only", request=request)
            data = {"post": self.remote[body["variables"]["id"]]}
        elif "channels(" in query:
            self.channels += 1
            data = {"channels": [{"id": "smoke-x", "service": "twitter",
                "organizationId": "smoke-org", "isDisconnected": False, "isLocked": False}]}
        else:
            self.assertIn("organizations", query)
            data = {"account": {"organizations": [{"id": "smoke-org"}]}}
        return httpx.Response(200, json={"data": data})

    def post(self, post_id):
        return publication.request(self.client, "GET", post_id + "/",
            params={"formats": "lexical,html", "include": "tags,authors"})[0]

    def edit(self, post, **changes):
        publication.request(self.client, "PUT", post["id"] + "/", json={"posts": [
            {"updated_at": post["updated_at"], **changes}]})
        return self.post(post["id"])

    def cleanup_posts(self):
        if self.retained:
            return
        for identity in self.identities:
            posts = publication.request(self.client, "GET", "", params={
                "filter": f"tag:newsroom-{identity}+status:[draft,published,scheduled]", "limit": "all", "include": "tags"})
            for post in posts:
                self.assertIn("#newsroom-" + identity, [tag["name"] for tag in post["tags"]])
                publication.request(self.client, "DELETE", post["id"] + "/")

    def fixture(self, source_image=False):
        item = self.submit(url="https://source.test/buffer-real-" + uuid4().hex)
        image = {"source_image": PNG, "source_image_mime": "image/png",
                 "source_image_url": "https://source.test/photo.png"} if source_image else None
        story = self.generate(item, source_image=image)["id"]
        with connect() as db:
            row = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story,)).fetchone()
        self.identities.append(str(row["integration_id"]))
        self.assertTrue(publication.process_publication(story))
        with connect() as db:
            row = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story,)).fetchone()
        self.assertEqual(row["status"], "published")
        return story, self.post(row["ghost_id"])

    def row(self, story):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_buffer_x_outbox WHERE story_id=%s", (story,)).fetchone()

    def advance(self, story):
        # Deterministic single-row processing in this run's isolated schema.
        with connect() as db:
            db.execute("UPDATE newsletter_buffer_x_outbox SET available_at=clock_timestamp()+interval '1 day'")
            db.execute("UPDATE newsletter_buffer_x_outbox SET available_at=clock_timestamp() WHERE story_id=%s", (story,))
        return buffer.process_buffer_x()

    def human(self, post, route):
        prefix = "ghost" if route == "staff-like" else "telegram"
        action = "publish" if route == "telegram-publish" else "feedback"
        body = {"ghost_staff_id": "a" * 24, "label": "like"} if prefix == "ghost" else {
            "telegram_user_id": 456, "telegram_chat_id": self.payload["telegram_chat_id"],
            "callback_id": "buffer-" + uuid4().hex, "message_id": 1234}
        if route == "telegram-like":
            body["label"] = "like"
        url = f'/api/{prefix}/posts/{post["id"]}/{action}'
        headers = {"Authorization": "Bearer " + ("operator-secret" if prefix == "ghost" else "bot-secret")}
        response = self.api.post(url, json=body, headers=headers)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual((result if action == "publish" else result["action"])["status"], "published")
        current = self.post(post["id"])
        self.assertEqual(current["status"], "published")
        self.assertEqual(current["feature_image"], post["feature_image"])
        self.assertEqual(self.api.post(url, json=body, headers=headers).status_code, 200)
        self.assertEqual(self.post(post["id"])["published_at"], current["published_at"])
        return current

    def sent(self, story, post):
        before = len(self.creates)
        page = self.client.get("http://ghost:2368" + urlsplit(post["url"]).path,
                               headers={"Host": self.origin.netloc})
        self.assertEqual(page.status_code, 200)
        self.assertIn(post["title"], page.text)
        self.assertTrue(self.advance(story))
        self.assertEqual(self.row(story)["status"], "submitted")
        self.assertEqual(self.creates[-1], {"channelId": "smoke-x", "text": post["title"] + "\n" + post["url"],
            "mode": "shareNow", "schedulingType": "automatic",
            "assets": [{"image": {"url": post["feature_image"]}}]})
        self.assertEqual(self.row(story)["payload"], self.creates[-1])
        self.assertEqual(self.media[-1][0], post["feature_image"])
        self.assertTrue(self.advance(story))
        row = self.row(story)
        self.assertEqual((row["status"], row["buffer_status"]), ("sent", "sent"))
        self.assertIsNotNone(row["sent_at"])
        self.assertTrue(row["external_link"].startswith("https://x.com/"))
        self.assertFalse(self.advance(story))
        self.assertEqual(len(self.creates), before + 1)

    def test_real_buffer_x(self):
        baseline, _ = self.fixture(source_image=True)
        self.assertFalse(buffer.process_buffer_x())
        self.assertEqual((self.row(baseline)["status"], self.row(baseline)["reason_code"]),
                         ("excluded", "activation_baseline"))
        self.assertEqual(self.creates, [])

        for route in ("staff-like", "telegram-like", "telegram-publish"):
            with self.subTest(route=route):
                story, post = self.fixture(source_image=route == "telegram-like")
                # Model a delivered managed draft without changing its saved intent.
                post = self.edit(post, status="draft", title="SYNTHETIC Buffer — " + route)
                self.assertTrue(self.advance(story))
                self.assertEqual(self.row(story)["status"], "waiting")
                with patch("newsletter.publication.generate_image", side_effect=AssertionError("AI on draft")):
                    publication.process_published_image(story)
                if route == "telegram-publish":
                    image = publication.upload_image(self.client, {"integration_id": uuid4(),
                        "generated_image": PNG, "image_mime": "image/png"})
                    post = self.edit(post, feature_image=image, feature_image_caption="SYNTHETIC editor photo")
                post = self.human(post, route)
                if route == "staff-like":
                    count = len(self.creates)
                    self.assertTrue(self.advance(story))
                    self.assertEqual(self.row(story)["status"], "waiting")
                    self.assertEqual(self.row(story)["reason_code"], "awaiting_image")
                    self.assertFalse(self.row(story)["mutation_pending"])
                    self.assertEqual(len(self.creates), count)
                    with patch("newsletter.publication.generate_image", return_value=(PNG, "image/png")) as generator:
                        for _ in range(4):
                            time.sleep(1.1)  # Real Ghost's second-precision optimistic image-write clock.
                            publication.process_published_image(story)
                            post = self.post(post["id"])
                            if post["feature_image"]:
                                break
                        generator.assert_called_once()
                    self.assertTrue(post["feature_image"])
                    self.assertEqual(post["feature_image_caption"], publication.ILLUSTRATION_LABEL)
                else:
                    original = post["feature_image"]
                    with patch("newsletter.publication.generate_image", side_effect=AssertionError("AI replaced photo")):
                        publication.process_published_image(story)
                    self.assertEqual(self.post(post["id"])["feature_image"], original)
                self.sent(story, post)

        count = len(self.creates)
        for status in ("weekly", "draft", "scheduled", "deleted"):
            with self.subTest(excluded=status):
                story, post = self.fixture(source_image=True)
                if status == "weekly":
                    self.edit(post, tags=[{"name": tag["name"]} for tag in post["tags"]] + [{"name": "weekly-newsletter"}])
                elif status == "scheduled":
                    post = self.edit(post, status="draft")
                    self.edit(post, status="scheduled", published_at="2099-01-01T00:00:00.000Z")
                elif status == "draft":
                    self.edit(post, status="draft")
                else:
                    post = self.edit(post, status="draft")
                    response = self.api.post(f'/api/ghost/posts/{post["id"]}/feedback',
                        json={"ghost_staff_id": "a" * 24, "label": "ignore"},
                        headers={"Authorization": "Bearer operator-secret"})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["action"]["status"], "deleted")
                self.assertTrue(self.advance(story))
                self.assertEqual(self.row(story)["status"], "excluded" if status == "deleted" else "waiting")
                if status == "deleted":
                    self.assertEqual(self.row(story)["reason_code"], "ghost_deleted")
                self.assertEqual(len(self.creates), count)

        story, post = self.fixture(source_image=True)
        self.assertTrue(self.advance(story))
        self.assertEqual(self.row(story)["status"], "submitted")
        submitted = self.row(story)
        count = len(self.creates)
        self.failure = "read"
        self.assertTrue(self.advance(story))
        self.assertEqual(self.row(story)["status"], "failed")
        self.assertEqual(self.row(story)["buffer_post_id"], submitted["buffer_post_id"])
        self.failure = None
        self.assertTrue(self.advance(story))
        self.assertEqual(self.row(story)["status"], "sent")
        self.assertEqual(len(self.creates), count)

        story, post = self.fixture(source_image=True)
        self.failure = "create"
        self.assertTrue(self.advance(story))
        saved = self.row(story)
        self.assertEqual((saved["status"], saved["mutation_pending"]), ("held", True))
        self.assertIsNone(saved["buffer_post_id"])
        self.assertNotIn("synthetic-buffer-only", str(saved))
        count = len(self.creates)
        self.failure = None
        initialize()
        self.edit(post, title="SYNTHETIC edited after uncertain Buffer create")
        for _ in range(3):
            self.assertFalse(self.advance(story))
        self.assertEqual(self.row(story)["payload"], saved["payload"])
        self.assertEqual(len(self.creates), count)
        self.assertEqual(self.channels, 6)  # Activation plus five create attempts.
        self.assertEqual(len(self.creates), 5)
        print("PASS: 10 managed fixtures; 3 human routes; 1 delayed generated image; "
              "source/editor reuse; 4 exclusions; 5 synthetic creates; 4 sent; read/create uncertainty; no resend")
        if self.prepare_persistence:
            evidence = {"schema": self.schema, "origin": os.environ["GHOST_PUBLIC_URL"],
                        "identities": self.identities}
            evidence["snapshot"] = snapshot(self.client, self.identities)
            EVIDENCE.write_text(json.dumps(evidence, ensure_ascii=False, sort_keys=True))
            EVIDENCE.chmod(0o600)
            self.retained = True
            print("PASS: retained persistence fixture at " + str(EVIDENCE))


def snapshot(client, identities):
    with connect() as db:
        tables = {}
        for table in TABLES:
            rows = db.execute(sql.SQL("SELECT to_jsonb(t) AS data FROM {} t").format(sql.Identifier(table))).fetchall()
            tables[table] = sorted((row["data"] for row in rows), key=lambda row: json.dumps(row, sort_keys=True))
    posts = []
    for identity in identities:
        posts.extend(publication.request(client, "GET", "", params={
            "filter": f"tag:newsroom-{identity}+status:[draft,published,scheduled]", "limit": "all",
            "formats": "lexical,html", "include": "tags,authors"}))
    images = {}
    for post in posts:
        if post["feature_image"]:
            response = client.get("http://ghost:2368" + urlsplit(post["feature_image"]).path)
            assert response.status_code == 200 and response.content == PNG
            images[post["feature_image"]] = hashlib.sha256(response.content).hexdigest()
    return {"tables": tables, "posts": sorted(posts, key=lambda post: post["id"]), "images": images}


def verify_persistence():
    evidence = json.loads(EVIDENCE.read_text())
    assert evidence["schema"].startswith("assessment_schema_")
    with patch.dict(os.environ, {"DATABASE_URL": os.environ["TEST_DATABASE_URL"],
            "PGOPTIONS": "-c search_path=" + evidence["schema"],
            "GHOST_API_URL": "http://ghost:2368", "GHOST_PUBLIC_URL": evidence["origin"],
            "GHOST_ADMIN_API_KEY": json.loads(STATE.read_text())["key"],
            "ASSESSMENT_ENABLED": "false", "GHOST_PUBLISHING_ENABLED": "true"}):
        real = httpx.HTTPTransport.handle_request
        def read_only(instance, request):
            assert request.method == "GET" and request.url.host == "ghost" and request.url.port == 2368
            return real(instance, request)
        with patch.object(httpx.HTTPTransport, "handle_request", read_only), httpx.Client(trust_env=False) as client:
            assert snapshot(client, evidence["identities"]) == evidence["snapshot"], "Persistence snapshot differs"
            initialize()
            assert snapshot(client, evidence["identities"]) == evidence["snapshot"], "Initialize changed saved state"
    print("PASS: exact seven-table, real Ghost and uploaded-media snapshots match; initialize preserves them")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--prepare-persistence", action="store_true")
    modes.add_argument("--verify-persistence", action="store_true")
    args = parser.parse_args()
    if args.verify_persistence:
        verify_persistence()
    else:
        if args.prepare_persistence and EVIDENCE.exists():
            parser.error("Retained evidence exists; preserve it before preparing another fixture")
        BufferXReal.prepare_persistence = args.prepare_persistence
        suite = unittest.TestSuite([BufferXReal("test_real_buffer_x")])
        raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
