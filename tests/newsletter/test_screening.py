"""Positive health gate and advisory duplicate flags.

PYTHONPATH=backend TEST_DATABASE_URL=postgresql://... python -m unittest discover -s tests/newsletter -p test_screening.py -v
"""

import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient
from psycopg import sql

from newsletter import screening, worker
from newsletter.app import app
from newsletter.db import connect, initialize
from newsletter.services import ServiceError

REAL_CLIENT = httpx.Client


def classified(label, confidence):
    return httpx.Response(200, json={"results": [{"label": label, "confidence": confidence,
                                                  "scores": {label: confidence}}]})


class ConfigurationTests(unittest.TestCase):
    def test_empty_or_unset_embedding_model_makes_no_requests_with_provider_keys(self):
        providers = {"RELEVANCE_FILTER_URL": "", "TYPESAFE_ENABLED": "false",
                     "EMBEDDING_BASE_URL": "https://api.openai.com/v1", "EMBEDDING_API_KEY": "embed-key",
                     "LLM_BASE_URL": "https://api.openai.com/v1", "LLM_API_KEY": "llm-key",
                     "IMAGE_BASE_URL": "https://api.openai.com/v1", "IMAGE_API_KEY": "image-key"}
        for model in (None, "", "   "):
            env = dict(providers)
            if model is not None:
                env["EMBEDDING_MODEL"] = model
            with self.subTest(model=model), patch.dict(os.environ, env, clear=True), \
                    patch("newsletter.worker.httpx.Client") as client:
                screening.validate()
                self.assertIsNone(screening.embedding_configuration())
                with self.assertRaises(ServiceError):
                    worker.screen(None, {}, None)
                client.assert_not_called()

    def test_settings_are_optional_and_validated(self):
        with patch.dict(os.environ, {"RELEVANCE_FILTER_URL": "", "EMBEDDING_MODEL": ""}):
            self.assertIsNone(screening.relevance_configuration())
            self.assertIsNone(screening.embedding_configuration())
        with patch.dict(os.environ, {"RELEVANCE_FILTER_URL": "https://classifier.dev/", "RELEVANCE_SKIP_CONFIDENCE": "",
                                     "CLASSIFY_API_KEY": ""}):
            self.assertEqual(screening.relevance_configuration(), ("https://classifier.dev", "", 0.85))
        with patch.dict(os.environ, {"RELEVANCE_FILTER_URL": "https://classifier.dev", "CLASSIFY_API_KEY": "workspace-key",
                                     "RELEVANCE_FILTER_API_KEY": "legacy-key"}, clear=True):
            self.assertEqual(screening.relevance_configuration(), ("https://classifier.dev", "workspace-key", 0.85))
        for env in ({"RELEVANCE_FILTER_URL": "http://classifier.dev"},
                    {"RELEVANCE_FILTER_URL": "https://user:pw@classifier.dev"},
                    {"RELEVANCE_FILTER_URL": "https://classifier.dev", "RELEVANCE_SKIP_CONFIDENCE": "0.2"},
                    {"EMBEDDING_MODEL": "m", "EMBEDDING_API_KEY": "k", "DUPLICATE_THRESHOLD": "high"}):
            with self.subTest(env=env), patch.dict(os.environ, env), self.assertRaises(ServiceError):
                screening.validate()
        # The text key is reused only for the same provider host.
        with patch.dict(os.environ, {"EMBEDDING_MODEL": "text-embedding-3-small", "EMBEDDING_API_KEY": "",
                                     "EMBEDDING_BASE_URL": "https://api.openai.com/v1",
                                     "LLM_BASE_URL": "https://openrouter.ai/api/v1", "LLM_API_KEY": "llm-key",
                                     "IMAGE_BASE_URL": "https://images.test/v1", "IMAGE_API_KEY": "other"}):
            self.assertIsNone(screening.embedding_configuration())
            # Text on OpenRouter, images on OpenAI: the OpenAI image key serves embeddings.
            with patch.dict(os.environ, {"IMAGE_BASE_URL": "https://api.openai.com/v1", "IMAGE_API_KEY": "image-key"}):
                self.assertEqual(screening.embedding_configuration()[2], "image-key")
        with patch.dict(os.environ, {"EMBEDDING_MODEL": "text-embedding-3-small", "EMBEDDING_API_KEY": "",
                                     "EMBEDDING_BASE_URL": "https://api.openai.com/v1",
                                     "LLM_BASE_URL": "https://api.openai.com/v1", "LLM_API_KEY": "llm-key",
                                     "DUPLICATE_THRESHOLD": "", "DUPLICATE_WINDOW_DAYS": ""}):
            self.assertEqual(screening.embedding_configuration(),
                             ("https://api.openai.com/v1", "text-embedding-3-small", "llm-key", 0.85, 14))

    def test_vectors_round_trip_and_compare(self):
        packed = screening.pack([1.0, 0.0, 0.5])
        self.assertEqual(list(screening.unpack(packed)), [1.0, 0.0, 0.5])
        self.assertAlmostEqual(screening.cosine([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(screening.cosine([1, 0], [0, 1]), 0.0)
        self.assertEqual(screening.cosine([1, 0], [1, 0, 0]), 0.0)

    def test_relevance_answers_and_failures(self):
        config = ("https://classifier.dev", "", 0.85)
        job = {"source_title": "WHO", "raw_content": "Cholera cases rise. " * 1000}
        def run(response):
            calls = []
            def respond(request):
                calls.append(request)
                if isinstance(response, Exception):
                    raise response
                return response
            with httpx.Client(transport=httpx.MockTransport(respond)) as client:
                return screening.check_relevance(client, job, config), calls
        (skip, score), calls = run(classified(screening.OTHER, 0.95))
        self.assertTrue(skip)
        self.assertAlmostEqual(score, 0.05)
        body = json.loads(calls[0].content)
        self.assertEqual(str(calls[0].url), "https://classifier.dev/v1/classify")
        self.assertEqual(body["labels"], [screening.HEALTH, screening.OTHER])
        self.assertFalse(body["share_data"])
        self.assertLessEqual(len(body["input"]), screening.TEXT_LIMIT)
        self.assertNotIn("authorization", calls[0].headers)
        with self.assertRaises(ServiceError):
            run(classified(screening.OTHER, 0.6))
        self.assertEqual(run(classified(screening.HEALTH, 0.99))[0], (False, 0.99))
        self.assertEqual(run(classified(screening.HEALTH, 0.7))[0], (False, 0.7))
        for confidence in (0.699, True, "0.99", float("nan")):
            with self.subTest(confidence=confidence), self.assertRaises((ServiceError, ValueError)):
                run(classified(screening.HEALTH, confidence))
        with self.assertRaises(ServiceError):
            run(classified(screening.OTHER, None))
        for failure in (httpx.Response(429), httpx.Response(200, json={"results": []}),
                        classified("sports", 0.99), httpx.ConnectError("down")):
            with self.subTest(failure=failure):
                with self.assertRaises(ServiceError):
                    run(failure)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required for PostgreSQL integration")
class ScreeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "newsletter_screening_" + uuid4().hex
        cls.env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PGOPTIONS": f"-c search_path={cls.schema}",
            "APP_TOKEN": "", "EPINEWS_REQUIRE_AUTH": "false", "GHOST_PUBLISHING_ENABLED": "false",
            "RELEVANCE_FILTER_URL": "https://classifier.test", "EMBEDDING_MODEL": "embed-test",
            "EMBEDDING_BASE_URL": "https://embed.test/v1", "EMBEDDING_API_KEY": "embed-key",
            "DUPLICATE_THRESHOLD": "0.9", "SOCIAL_WEBHOOK_URLS": "",
        })
        cls.env.start()
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
        initialize()
        initialize()  # The status constraint migration is idempotent.

    @classmethod
    def tearDownClass(cls):
        try:
            with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))
        finally:
            cls.env.stop()

    def setUp(self):
        with connect() as db:
            db.execute("TRUNCATE newsletter_sources,newsletter_columns,newsletter_state RESTART IDENTITY CASCADE")
        initialize()
        self.label = (screening.HEALTH, 0.97)
        self.vectors = {}
        self.calls = []
        patcher = patch("newsletter.worker.httpx.Client", side_effect=lambda **kwargs: REAL_CLIENT(
            transport=httpx.MockTransport(self.respond), **kwargs))
        patcher.start()
        self.addCleanup(patcher.stop)

    def respond(self, request):
        self.calls.append(request.url.host)
        if request.url.host == "classifier.test":
            return classified(*self.label)
        self.assertEqual(request.headers["authorization"], "Bearer embed-key")
        text = json.loads(request.content)["input"]
        return httpx.Response(200, json={"data": [{"embedding": self.vectors.get(text.split("\n\n")[0], [0, 0, 1, 0, 0, 0, 0, 0])}]})

    def job(self, title, story=False):
        """A claimed job, as process_one holds it just before generation."""
        token = uuid4()
        with connect() as db:
            source = db.execute("SELECT id FROM newsletter_sources LIMIT 1").fetchone() or db.execute(
                "INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'Feed','https://feed.test/rss') RETURNING id",
                (uuid4(),)).fetchone()
            job = db.execute("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,raw_content,
                status,claim_token,lease_until,attempts,source_published_at) VALUES (%s,%s,%s,'https://feed.test/a','Article body.',
                'processing',%s,now()+interval '5 minutes',1,(now() AT TIME ZONE 'Asia/Riyadh')::date) RETURNING *""",
                             (source["id"], uuid4().hex, title, token)).fetchone()
            if story:
                column = db.execute("SELECT min(id) AS id FROM newsletter_columns").fetchone()["id"]
                db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body)
                    VALUES (%s,%s,%s,'نص')""", (job["id"], column, "خبر " + title))
        return job, token

    def row(self, job):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone()

    def test_confident_non_health_articles_are_skipped_and_retry_rechecks(self):
        self.label = (screening.OTHER, 0.97)
        job, token = self.job("Football final")
        with connect() as db:
            self.assertTrue(worker.screen(db, job, token))
        row = self.row(job)
        self.assertEqual((row["status"], row["claim_token"]), ("skipped", None))
        self.assertAlmostEqual(row["relevance"], 0.03, places=5)
        self.assertNotIn("embed.test", self.calls)  # No embedding is bought for a skipped article.
        api = TestClient(app)
        self.assertEqual(api.get("/api/status").json()["counts"]["skipped"], 1)
        self.assertEqual(api.get("/api/status").json()["screening"],
                         {"relevance": True, "legacy_classifier_active": True, "duplicates": True})
        self.assertEqual(api.get("/api/jobs").json()[0]["status"], "skipped")
        self.assertEqual(api.post(f"/api/jobs/{job['id']}/retry").status_code, 200)
        row = self.row(job)
        self.assertEqual((row["status"], row["relevance_override"]), ("pending", False))
        # Even a historical override cannot bypass the classifier.
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET relevance_override=true,status='processing',claim_token=%s,lease_until=now()+interval '5 minutes' WHERE id=%s",
                       (token, job["id"]))
            row = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone()
            self.calls.clear()
            self.assertTrue(worker.screen(db, row, token))
        self.assertIn("classifier.test", self.calls)

    def test_similar_articles_are_flagged_not_dropped(self):
        pad = [0] * 5  # Real embeddings have hundreds of dimensions; at least 8 are required.
        self.vectors = {"WHO cholera": [1, 0, 0] + pad, "ReliefWeb cholera": [0.95, 0.1, 0] + pad, "Heat wave": [0, 1, 0] + pad}
        first, _ = self.job("WHO cholera", story=True)
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET embedding=%s,embedding_model='embed-test' WHERE id=%s",
                       (screening.pack([1, 0, 0] + pad), first["id"]))
        duplicate, token = self.job("ReliefWeb cholera")
        with connect() as db:
            self.assertFalse(worker.screen(db, duplicate, token))  # Generation still goes ahead.
        row = self.row(duplicate)
        self.assertEqual(row["duplicate_of_job"], first["id"])
        self.assertGreater(row["duplicate_score"], 0.9)
        self.assertAlmostEqual(row["relevance"], 0.97, places=5)
        self.assertEqual(row["embedding_model"], "embed-test")
        self.assertEqual(row["relevance_version"], screening.RELEVANCE_VERSION)
        other, token = self.job("Heat wave")
        with connect() as db:
            self.assertFalse(worker.screen(db, other, token))
        self.assertIsNone(self.row(other)["duplicate_of_job"])
        # The review queue names the earlier story.
        with connect() as db:
            column = db.execute("SELECT min(id) AS id FROM newsletter_columns").fetchone()["id"]
            db.execute("INSERT INTO newsletter_stories(job_id,column_id,headline,body) VALUES (%s,%s,'مكرر','نص')",
                       (duplicate["id"], column))
        story = next(s for s in TestClient(app).get("/api/stories").json() if s["headline"] == "مكرر")
        self.assertEqual(story["duplicate_headline"], "خبر WHO cholera")
        self.assertGreater(story["duplicate_score"], 0.9)

    def test_outages_hold_and_lost_claims_stop(self):
        def down(request):
            raise httpx.ConnectError("down", request=request)
        self.respond = down
        job, token = self.job("Measles")
        with connect() as db, self.assertRaises(ServiceError):
            worker.screen(db, job, token)
        row = self.row(job)
        self.assertEqual((row["status"], row["embedding"], row["relevance"]), ("processing", None, None))
        lost, token = self.job("Mpox")
        self.respond = lambda request: classified(screening.HEALTH, 0.95)
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET claim_token=%s WHERE id=%s", (uuid4(), lost["id"]))
            self.assertTrue(worker.screen(db, lost, token))
        with patch.dict(os.environ, {"RELEVANCE_FILTER_URL": "", "EMBEDDING_MODEL": ""}), connect() as db:
            self.calls.clear()
            with self.assertRaises(ServiceError):
                worker.screen(db, job, token)
            self.assertEqual(self.calls, [])

    def test_disabled_or_uncertain_classifier_never_calls_generation(self):
        for disabled in (True, False):
            job, _ = self.job("Weekly health report")
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET status='pending',claim_token=NULL,lease_until=NULL WHERE id=%s", (job["id"],))
            self.label = (screening.HEALTH, 0.69)
            with patch.dict(os.environ, {"RELEVANCE_FILTER_URL": "" if disabled else "https://classifier.test"}), \
                    patch.object(worker, "llm_configured", return_value=True), \
                    patch.object(worker, "generate_story") as generate:
                self.assertTrue(worker.process_one(job_id=job["id"]))
                generate.assert_not_called()
            row = self.row(job)
            self.assertEqual(row["status"], "retired")
            self.assertIsNone(row["claim_token"])
            self.assertIsNone(row["relevance_version"])


if __name__ == "__main__":
    unittest.main()
