"""Real Ghost date regression in retained acquisition smoke (worker held).

Inside the smoke backend, with current source/tests available:
SMOKE_VOLUME_PREFIX=epinews-smoke-acquisition-20261020 \
TEST_DATABASE_URL="$DATABASE_URL" PYTHONPATH=/app:/checks \
python /checks/check_publication_dates_real.py

Synthetic capture/model only; real Ghost, SQL, human-action routes and public HTTP.
No lifespan or global queue drain. Removes this run's posts and isolated schema.
"""

import json
import os
import unittest
from contextlib import contextmanager
from datetime import date, datetime, timezone
from html import escape
from html.parser import HTMLParser
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from ghost_smoke import STATE
from newsletter import publication
from newsletter.db import connect
from newsletter.digest import local_today, stories_for
from test_fast_track import FastTrackTests


@contextmanager
def read_only():
    real = httpx.HTTPTransport.handle_request

    def guarded(transport, request):
        assert request.method == "GET", "Replay attempted a Ghost write"
        return real(transport, request)

    with patch.object(httpx.HTTPTransport, "handle_request", guarded):
        yield


class Links(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.paths = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.paths.append(urlsplit(dict(attrs).get("href", "")).path)


class PublicationDatesReal(FastTrackTests):
    def setUp(self):
        self.assertEqual(os.environ.get("SMOKE_VOLUME_PREFIX"),
                         "epinews-smoke-acquisition-20261020")
        key = json.loads(STATE.read_text())["key"]
        super().setUp()
        env = patch.dict(os.environ, {
            "GHOST_API_URL": "http://ghost:2368", "GHOST_PUBLIC_URL": "http://localhost:19081",
            "GHOST_ADMIN_API_KEY": key, "GHOST_PUBLISHING_ENABLED": "true",
            "EPINEWS_REQUIRE_AUTH": "true",
        })
        env.start()
        self.addCleanup(env.stop)
        self.client = httpx.Client(timeout=30)
        self.addCleanup(self.client.close)

    def post(self, ghost_id):
        return publication.request(self.client, "GET", ghost_id + "/",
            params={"formats": "lexical,html", "include": "tags,authors"})[0]

    def cleanup_posts(self, integration_id):
        # The unique integration tag also finds a created post after a lost DB ack.
        posts = publication.request(self.client, "GET", "", params={
            "filter": f"tag:newsroom-{integration_id}+status:[draft,published,scheduled]",
            "limit": "all", "include": "tags"})
        for post in posts:
            self.assertIn("#newsroom-" + str(integration_id), [t["name"] for t in post["tags"]])
            publication.request(self.client, "DELETE", post["id"] + "/")

    def snapshot(self, item, story):
        with connect() as db:
            return (db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone(),
                    db.execute("SELECT * FROM newsletter_stories WHERE id=%s", (story["id"],)).fetchone())

    def current_date(self, post, started):
        self.assertEqual(post["status"], "published")
        stamp = datetime.fromisoformat(post["published_at"].replace("Z", "+00:00"))
        self.assertLessEqual(started.replace(microsecond=0), stamp)
        self.assertLessEqual(stamp, datetime.now(timezone.utc))

    def grouping(self, story_id, source_date, fallback_date):
        news_date = source_date or fallback_date
        with connect() as db:
            selected = stories_for(db, news_date, news_date)  # Actual Ghost lookup.
            entry, = [s for s in selected if s["id"] == story_id]
            self.assertEqual(entry["news_date"], news_date.isoformat())
            self.assertEqual(entry["source_published_at"], source_date.isoformat() if source_date else None)
            if source_date:
                self.assertNotIn(story_id, [s["id"] for s in stories_for(db, fallback_date, fallback_date)])

    def test_real_publication_dates(self):
        editorial_fields = ("title", "lexical", "html", "tags", "authors", "primary_author",
            "slug", "custom_excerpt", "feature_image", "feature_image_alt", "feature_image_caption",
            "featured", "visibility", "codeinjection_head", "codeinjection_foot", "canonical_url")
        published = {}
        for index, source_date in enumerate((None, date(2019, 1, 2), date(2099, 1, 2))):
            with self.subTest(source_date=source_date):
                url = "https://source.test/publication-date-" + uuid4().hex
                item = self.submit(message_id=810 + index, url=url)
                story = self.generate(item, source_date)
                before = self.snapshot(item, story)
                self.assertEqual(before[0]["source_published_at"], source_date)
                with connect() as db:
                    row = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s",
                                     (story["id"],)).fetchone()
                self.addCleanup(self.cleanup_posts, row["integration_id"])
                today = local_today()
                started = datetime.now(timezone.utc)
                self.assertTrue(publication.process_publication(story["id"]))
                with connect() as db:
                    delivered = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s",
                                           (story["id"],)).fetchone()
                self.assertEqual(delivered["status"], "published")
                post = self.post(delivered["ghost_id"])
                self.current_date(post, started)
                self.assertIn(escape(before[0]["source_url"], quote=True), post["html"])
                self.assertIn(escape(before[0]["source_title"]), post["html"])
                self.assertIn((source_date or before[0]["captured_at"]).isoformat(), post["html"])
                self.grouping(story["id"], source_date, today)
                with read_only():
                    replay = self.submit(message_id=910 + index, url=url)
                    self.assertEqual(replay["status"], "published")
                    self.assertEqual(replay["job_id"], item["job_id"])
                    self.due(story["id"])
                    self.assertTrue(publication.process_publication(story["id"]))
                    self.assertEqual(self.post(post["id"])["published_at"], post["published_at"])

                # Native editorial save models a delivered, backdated legacy draft.
                publication.request(self.client, "PUT", post["id"] + "/", params={"source": "html"},
                    json={"posts": [{"updated_at": post["updated_at"], "status": "draft",
                        "published_at": "2019-01-01T00:00:00.000Z",
                        "title": "SYNTHETIC date regression — ليس خبراً حقيقياً",
                        "html": post["html"] + "<p>نص محرر محفوظ للاختبار.</p>",
                        "custom_excerpt": "SYNTHETIC human edit", "featured": True}]})
                draft = self.post(post["id"])
                self.assertEqual(draft["status"], "draft")
                self.assertTrue(draft["published_at"].startswith("2019-01-01T"))
                route = f'/api/{"ghost" if index == 0 else "telegram"}/posts/{post["id"]}/'
                body = {"telegram_user_id": 456, "telegram_chat_id": self.payload["telegram_chat_id"],
                        "callback_id": "date-" + uuid4().hex, "message_id": 1010 + index}
                if index == 0:
                    body = {"ghost_staff_id": "a" * 24, "label": "like"}
                elif index == 1:
                    body["label"] = "like"
                route += "publish" if index == 2 else "feedback"
                headers = {"Authorization": "Bearer " + ("operator-secret" if index == 0 else "bot-secret")}
                started = datetime.now(timezone.utc)
                response = self.api.post(route, json=body, headers=headers)
                self.assertEqual(response.status_code, 200, "Human action failed")
                result = response.json()
                self.assertEqual((result if index == 2 else result["action"])["status"], "published")
                after = self.post(post["id"])
                self.current_date(after, started)
                self.assertEqual({k: after[k] for k in editorial_fields},
                                 {k: draft[k] for k in editorial_fields})
                with read_only():
                    replay = self.api.post(route, json=body, headers=headers)
                    self.assertEqual(replay.status_code, 200, "Human action replay failed")
                    self.assertEqual(self.post(post["id"])["published_at"], after["published_at"])
                self.assertEqual(self.snapshot(item, story), before)
                self.grouping(story["id"], source_date, today)
                path = urlsplit(after["url"]).path
                published[path] = (after["published_at"], after["updated_at"])
                page = self.client.get("http://ui:8080" + path, headers={"Host": "localhost:19081"})
                self.assertEqual(page.status_code, 200)
                self.assertIn("نص محرر محفوظ للاختبار.", page.text)

        news = self.client.get("http://ui:8080/news/", headers={"Host": "localhost:19081"})
        self.assertEqual(news.status_code, 200)
        links = Links(news.text).paths
        self.assertTrue(set(published) <= set(links), "Newly published posts missing from news")
        self.assertEqual(sorted(published, key=links.index),
                         sorted(published, key=published.get, reverse=True),
                         "News must follow actual publication time, independently of source dates")


if __name__ == "__main__":
    # Explicit suite: never run the inherited mocked-Ghost unit tests here.
    suite = unittest.TestSuite([PublicationDatesReal("test_real_publication_dates")])
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
