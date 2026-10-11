"""Weekly newsletter drafts: grounded model output, one Ghost draft per week, safe reconciliation.

PYTHONPATH=backend TEST_DATABASE_URL=postgresql://... python -m unittest discover -s tests/newsletter -p test_digest.py -v
"""

import json
import os
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from newsletter import digest
from newsletter.app import app
from newsletter.db import connect, initialize
from newsletter.services import ServiceError


KEY = "a" * 24 + ":" + "b" * 64
REAL_CLIENT = httpx.Client


class CalendarTests(unittest.TestCase):
    def test_advisory_context_cannot_supply_story_ids_or_figures(self):
        story = {"id": 1, "topic": "صحة", "headline": "خبر", "body": "37 حالة",
                 "prediction": {"preference": {"choice": "downrank"}, "eligible": False}}
        preferences = {"cutoff": "2026-10-11T00:00:00+00:00", "omitted": 2,
                       "examples": [{"story_id": 99, "label": "like", "snapshot": {"body": "999 حالة"}}]}
        supplied = []
        output = {"intro": "مقدمة", "top_story_ids": [1]}

        def respond(request):
            supplied.append(json.loads(json.loads(request.content)["messages"][1]["content"]))
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(output)}}]})

        with patch.dict(os.environ, {"LLM_BASE_URL": "http://model.test/v1", "LLM_API_KEY": "fixture",
                                     "LLM_MODEL": "fixture"}), patch("newsletter.digest.httpx.Client",
                side_effect=lambda **kwargs: REAL_CLIENT(transport=httpx.MockTransport(respond), **kwargs)):
            self.assertEqual(digest.generate_digest([story], preferences).top_story_ids, [1])
            self.assertEqual(supplied[0]["editorial_preferences"], preferences)
            self.assertEqual(supplied[0]["stories"][0]["jev_prediction"], story["prediction"])
            for change in ({"top_story_ids": [99]}, {"number": {"story_id": 1, "figure": "999 حالة", "caption": "عدد"}},
                           {"intro": "رُصدت 999 حالة"}, {"study": {"story_id": 1, "summary": "رُصدت 999 حالة"}},
                           {"number": {"story_id": 1, "figure": "37 حالة", "caption": "رُصدت 999 حالة"}}):
                with self.subTest(change=change):
                    output = {"intro": "مقدمة", "top_story_ids": [1], **change}
                    with self.assertRaises(ServiceError):
                        digest.generate_digest([story], preferences)
            for figure in ("37", "٣٧", "1,999", "١٬٩٩٩", "١،٩٩٩", "18.5%", "١٨٫٥٪", "18 %"):
                with self.subTest(valid_figure=figure):
                    story["body"] = f"رُصدت {figure} حالة"
                    output = {"intro": story["body"], "top_story_ids": [1],
                              "study": {"story_id": 1, "summary": story["body"]},
                              "number": {"story_id": 1, "figure": figure, "caption": story["body"]}}
                    self.assertEqual(digest.generate_digest([story], preferences).intro, story["body"])
            story["body"] = "1999 حالة و١٩٩٩ حالة و18 حالة و١٨ حالة"
            for figure in ("999", "٩٩٩", "18%", "١٨٪"):
                for field in ("intro", "study", "number"):
                    with self.subTest(ungrounded_figure=figure, field=field):
                        change = {"intro": figure} if field == "intro" else {field: (
                            {"story_id": 1, "summary": figure} if field == "study" else
                            {"story_id": 1, "figure": "18", "caption": figure})}
                        output = {"intro": "مقدمة", "top_story_ids": [1], **change}
                        with self.assertRaises(ServiceError):
                            digest.generate_digest([story], preferences)
            story["body"] = "37 حالة"
            other = {**story, "id": 2, "body": "999 حالة"}
            for field in ("study", "number"):
                with self.subTest(reference_scope=field):
                    change = {field: ({"story_id": 1, "summary": "999 حالة"} if field == "study" else
                                      {"story_id": 1, "figure": "37", "caption": "999 حالة"})}
                    output = {"intro": "999 حالة", "top_story_ids": [1], **change}
                    with self.assertRaises(ServiceError):
                        digest.generate_digest([story, other], preferences)
            output = {"intro": "37 حالة و999 حالة", "top_story_ids": [1],
                      "study": {"story_id": 1, "summary": "37 حالة"},
                      "number": {"story_id": 1, "figure": "37", "caption": "37 حالة"}}
            self.assertEqual(digest.generate_digest([story, other], preferences).intro, output["intro"])

    def test_awareness_days_and_weekday_configuration(self):
        days = digest.awareness_days(date(2026, 10, 5))
        self.assertEqual(days, [(date(2026, 10, 10), "اليوم العالمي للصحة النفسية")])
        self.assertEqual(digest.awareness_days(date(2026, 8, 1)), [])
        for day, iso, mmwr in ((date(2026, 10, 5), (2026, 41), (2026, 40)), (date(2026, 1, 1), (2026, 1), (2025, 53)),
                               (date(2025, 12, 31), (2026, 1), (2025, 53)), (date(2027, 1, 1), (2026, 53), (2026, 52)),
                               (date(2021, 1, 3), (2020, 53), (2021, 1))):
            with self.subTest(day=day):
                self.assertEqual(digest.epi_week(day, "iso")[:2], iso)
                self.assertEqual(digest.epi_week(day, "mmwr")[:2], mmwr)
        self.assertEqual(digest.reporting_week(date(2026, 10, 8), "iso"), (2026, 40, date(2026, 9, 28), date(2026, 10, 4)))
        self.assertEqual(digest.reporting_week(date(2026, 10, 8), "mmwr"), (2026, 39, date(2026, 9, 27), date(2026, 10, 3)))
        # A Monday issue reports the week that ended the day before.
        self.assertEqual(digest.reporting_week(date(2026, 10, 5), "iso")[1], 40)
        for value, expected in (("", "mmwr"), (" ISO ", "iso"), ("mmwr", "mmwr")):
            with self.subTest(system=value), patch.dict(os.environ, {"NEWSLETTER_EPI_WEEK": value}):
                self.assertEqual(digest.epi_system(), expected)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(digest.epi_system(), "mmwr")
        # A Sunday issue reports the MMWR week that ended on Saturday.
        self.assertEqual(digest.reporting_week(date(2026, 10, 4)), (2026, 39, date(2026, 9, 27), date(2026, 10, 3)))
        with patch.dict(os.environ, {"NEWSLETTER_EPI_WEEK": "cdc"}), self.assertRaises(ServiceError):
            digest.epi_system()

    def test_header_names_the_epidemiological_week(self):
        stories = [{"id": 1, "headline": "خبر", "body": "نص", "publication_url": "https://news.test/a/", "ghost_status": "published"}]
        model = digest.DigestInput(intro="مقدمة.", top_story_ids=[1])
        title, body = digest.render_digest(stories, model, date(2026, 10, 8), digest.reporting_week(date(2026, 10, 8), "iso"), "iso")
        self.assertEqual(title, "نشرة رادار صحة | الأسبوع الوبائي 40 لعام 2026")
        self.assertTrue(body.startswith("<p><strong>الأسبوع الوبائي 40 لعام 2026</strong> · 28 سبتمبر 2026 – 4 أكتوبر 2026"))
        self.assertIn("منظمة الصحة العالمية (من الاثنين إلى الأحد)", body)
        _, body = digest.render_digest(stories, model, date(2026, 10, 18), digest.reporting_week(date(2026, 10, 18)))
        self.assertTrue(body.startswith("<p><strong>الأسبوع الوبائي 41 لعام 2026</strong> · 11 – 17 أكتوبر 2026"))
        self.assertIn("CDC (من الأحد إلى السبت)", body)
        for value, expected in (("", None), ("Thursday", 3), (" monday ", 0)):
            with self.subTest(value=value), patch.dict(os.environ, {"NEWSLETTER_WEEKDAY": value}):
                self.assertEqual(digest.scheduled_weekday(), expected)
        with patch.dict(os.environ, {"NEWSLETTER_WEEKDAY": "khamis"}), self.assertRaises(ServiceError):
            digest.scheduled_weekday()


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required for PostgreSQL integration")
class DigestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "newsletter_digest_" + uuid4().hex
        cls.env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PGOPTIONS": f"-c search_path={cls.schema}",
            "GHOST_PUBLISHING_ENABLED": "true", "GHOST_API_URL": "http://ghost:2368",
            "GHOST_PUBLIC_URL": "https://news.test", "GHOST_ADMIN_API_KEY": KEY,
            "LLM_BASE_URL": "http://model.test/v1", "LLM_API_KEY": "llm-secret", "LLM_MODEL": "fixture",
            "APP_TOKEN": "", "NEWSROOM_REQUIRE_AUTH": "false", "NEWSLETTER_WEEKDAY": "", "NEWSLETTER_EPI_WEEK": "mmwr",
        })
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
        with connect() as db:
            db.execute("TRUNCATE newsletter_sources,newsletter_columns,newsletter_state,newsletter_digests RESTART IDENTITY CASCADE")
        initialize()
        self.issued = digest.local_today()
        self.week = digest.reporting_week(self.issued)
        inside = self.week[2] + timedelta(days=2)
        self.stories = {
            "cholera": self.story("الكوليرا <script>x</script>", "أكدت السلطات 37 حالة كوليرا في عدن.\n\nتدعو المنظمة إلى الترصّد.", inside),
            "study": self.story("دراسة أولية عن لقاح الإنفلونزا", "انخفضت حالات دخول المستشفيات بنسبة 18% وفق بيانات أولية.", None,
                                created=self.week[3]),
            "draft": self.story("مسودة لم تُنشر", "نص المسودة.", self.week[3], ghost_status="draft"),
            "old": self.story("خبر قديم", "قديم 99 حالة.", self.week[2] - timedelta(days=1)),
            "current": self.story("خبر هذا الأسبوع", "جديد 12 حالة.", self.week[3] + timedelta(days=1)),
        }
        self.remote = None
        self.mode = "ok"
        self.calls = []
        self.selection_requests = []
        ids = self.stories
        self.model = {"intro": "أسبوع تركّز على الكوليرا واللقاحات.",
                      "top_story_ids": [ids["cholera"], ids["study"], ids["draft"]],
                      "outbreaks": [{"story_id": ids["cholera"], "disease": "الكوليرا", "place": "عدن", "figure": "37 حالة"}],
                      "number": {"story_id": ids["study"], "figure": "18%", "caption": "انخفاض دخول المستشفيات"},
                      "study": {"story_id": ids["study"], "summary": "بيانات أولية تشير إلى انخفاض دخول المستشفيات."}}
        self.client_patch = patch("newsletter.digest.httpx.Client", side_effect=lambda **kwargs: REAL_CLIENT(
            transport=httpx.MockTransport(self.respond), **kwargs))
        self.client_patch.start()
        self.addCleanup(self.client_patch.stop)

    def story(self, headline, body, news_day, ghost_status="published", created=None):
        """news_day is the source date; without one, the Saudi generation date decides the week."""
        with connect() as db:
            column = db.execute("SELECT min(id) AS id FROM newsletter_columns").fetchone()["id"]
            source = db.execute("SELECT id FROM newsletter_sources LIMIT 1").fetchone()
            if source is None:
                source = db.execute("""INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'WHO',
                    'https://who.test/rss') RETURNING id""", (uuid4(),)).fetchone()
            job = db.execute("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,raw_content,status,
                source_published_at) VALUES (%s,%s,'WHO','https://who.test/a','raw','complete',%s) RETURNING id""",
                             (source["id"], uuid4().hex, news_day)).fetchone()["id"]
            generated = created if isinstance(created, datetime) else (
                datetime.combine(created or self.issued, datetime.min.time(), timezone.utc) + timedelta(hours=9))
            story = db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body,created_at)
                VALUES (%s,%s,%s,%s,%s) RETURNING id""", (job, column, headline, body, generated)).fetchone()["id"]
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,status,ghost_status,publication_url,published_revision)
                VALUES (%s,%s,'published',%s,%s,1)""", (story, uuid4(), ghost_status, f"https://news.test/s{story}/"))
            return story

    def respond(self, request):
        self.calls.append(request)
        if request.url.host == "model.test":
            context = json.loads(json.loads(request.content)["messages"][1]["content"])
            self.selection_requests.append(context)
            supplied = context["stories"]
            self.supplied = {item["id"] for item in supplied}
            if self.mode == "model-failure":
                with connect() as db:
                    self.frozen = db.execute("SELECT selection_inputs FROM newsletter_digests").fetchone()["selection_inputs"]
                self.assertIsNotNone(self.frozen, "Selection inputs must commit before the provider call")
                raise httpx.ReadTimeout("lost")
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(self.model)}}]})
        self.assertEqual(request.url.host, "ghost")
        if request.method == "GET":
            slug = request.url.params["filter"].removeprefix("tag:")
            found = self.remote and any(t["slug"] == slug for t in self.remote["tags"])
            return httpx.Response(200, json={"posts": [self.remote] if found else []})
        self.assertEqual(request.method, "POST", "Newsletter drafts are never updated")
        if self.mode == "timeout-before":
            raise httpx.ReadTimeout("lost")
        data = json.loads(request.content)["posts"][0]
        self.assertIsNone(self.remote, "Duplicate POST")
        self.remote = {**data, "id": uuid4().hex[:24], "url": "https://news.test/p/preview/",
                       "updated_at": "2026-10-08T00:00:00.000Z",
                       "tags": [{"id": uuid4().hex[:24], **t, "visibility": "internal" if t["name"].startswith("#") else "public"}
                                for t in data["tags"]]}
        if self.mode == "timeout-after":
            raise httpx.ReadTimeout("lost")
        return httpx.Response(200, json={"posts": [self.remote]})

    def posts(self):
        return sum(r.method == "POST" and r.url.host == "ghost" for r in self.calls)

    def feedback(self, story_id, label, body="تفضيل محفوظ"):
        with connect() as db:
            db.execute("""INSERT INTO newsletter_feedback_events(story_id,label,snapshot)
                VALUES (%s,%s,%s)""", (story_id, label, Jsonb({"headline": "مثال", "body": body})))

    def prediction(self, story_id, *, revision=1, rubric="health-v3", model="jev-1.13.0", future=False):
        result = {"preference": {"choice": "downrank", "confidence": 0.9},
                  "fidelity": {"choice": "needs_correction", "confidence": 0.9}, "scores": {}}
        with connect() as db:
            return db.execute("""INSERT INTO newsletter_assessments(story_id,story_revision,model,rubric_version,request_id,
                source,brief,context,input_hash,status,fidelity_verdict,fidelity_confidence,evidence_score,
                significance_score,updates_score,eligible,result,completed_at)
                VALUES (%s,%s,%s,%s,%s,'{}','{}','{}',%s,'complete','needs_correction',0.9,1,1,1,false,%s,
                    clock_timestamp() + %s::interval) RETURNING id""",
                (story_id, revision, model, rubric, uuid4(), "a" * 64, Jsonb(result),
                 "1 day" if future else "0 seconds")).fetchone()["id"]

    def test_preferences_are_bounded_and_predictions_are_current_advisory_only(self):
        for index in range(16):
            example = self.story(f"مثال {index}", "قديم", self.week[2] - timedelta(days=1))
            self.feedback(example, "like" if index % 2 else "ignore")
        self.feedback(self.stories["old"], "like", "ن" * 10000)
        self.feedback(self.stories["cholera"], "ignore")
        expected = self.prediction(self.stories["cholera"])
        self.prediction(self.stories["cholera"], revision=2)
        self.prediction(self.stories["cholera"], rubric="health-v2")
        self.prediction(self.stories["cholera"], model="other-model")
        self.prediction(self.stories["cholera"], future=True)
        row = digest.build_digest(self.issued)
        context = self.selection_requests[0]
        examples = context["editorial_preferences"]
        self.assertEqual((len(examples["examples"]), examples["omitted"]), (12, 5))
        self.assertLessEqual(len(json.dumps(examples, ensure_ascii=False).encode()), 8000)
        self.assertEqual(sum(e["label"] == "like" for e in examples["examples"]), 6)
        self.assertNotIn(self.stories["cholera"], {e["story_id"] for e in examples["examples"]})
        predictions = {s["id"]: s["jev_prediction"] for s in context["stories"]}
        self.assertEqual(predictions[self.stories["cholera"]]["assessment_id"], expected)
        self.assertIsNone(predictions[self.stories["study"]])
        self.assertEqual(row["story_count"], 3, "Downrank/ineligible predictions never remove delivered stories")
        self.assertIn(self.stories["cholera"], self.supplied)

    def test_provider_failure_reuses_committed_selection_inputs(self):
        self.feedback(self.stories["old"], "like", "نص التفضيل الأصلي")
        self.prediction(self.stories["cholera"])
        self.mode = "model-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        self.assertEqual(self.posts(), 0)
        original = self.selection_requests[0]
        with connect() as db:
            db.execute("UPDATE newsletter_stories SET body='نص تغير بعد الفشل' WHERE id=%s", (self.stories["cholera"],))
        self.feedback(self.stories["old"], "clear")
        self.prediction(self.stories["cholera"])
        self.story("خبر وصل لاحقًا", "نص جديد", self.week[2])
        self.mode = "ok"
        with patch("newsletter.digest.stories_for", side_effect=AssertionError("Frozen stories must be reused")), \
                patch("newsletter.digest.preference_examples", side_effect=AssertionError("Frozen labels must be reused")):
            row = digest.build_digest(self.issued)
        self.assertEqual(self.selection_requests[1], original)
        self.assertEqual(row["selection_inputs"], self.frozen)
        self.assertIn("37 حالة", row["html"])
        self.assertNotIn("نص تغير بعد الفشل", row["html"])
        self.assertEqual(self.posts(), 1)

    def test_legacy_rendered_issue_is_reused_without_selection_or_extra_write(self):
        self.mode = "timeout-after"
        row = digest.build_digest(self.issued)
        with connect() as db:
            db.execute("UPDATE newsletter_digests SET selection_inputs=NULL WHERE id=%s", (row["id"],))
        self.mode = "ok"
        with patch("newsletter.digest.preference_examples", side_effect=AssertionError("Rendered issue is intact")), \
                patch("newsletter.digest.generate_digest", side_effect=AssertionError("Do not regenerate")):
            resumed = digest.build_digest(self.issued)
        self.assertEqual((resumed["title"], resumed["html"]), (row["title"], row["html"]))
        self.assertEqual(resumed["status"], "delivered")
        self.assertEqual(self.posts(), 1)

    def test_grounded_draft_created_once(self):
        row = digest.build_digest(self.issued)
        self.assertEqual((row["status"], row["story_count"], row["week_start"]), ("delivered", 3, self.week[2]))
        self.assertEqual((row["epi_year"], row["epi_week"], row["epi_system"]), (self.week[0], self.week[1], "mmwr"))
        self.assertEqual(self.supplied, {self.stories[key] for key in ("cholera", "study", "draft")})
        self.assertEqual(self.remote["status"], "draft")
        self.assertEqual([(t["slug"], t["visibility"]) for t in self.remote["tags"]],
                         [("newsroom-" + str(row_integration(row)), "internal"), ("weekly-newsletter", "public")])
        body = self.remote["html"]
        for heading in ("أبرز أخبار الأسبوع", "رصد الأوبئة", "رقم الأسبوع", "دراسة الأسبوع مبسّطة",
                        "معلومة طبية", "نصيحة موسمية", "لا تُغني عن استشارة الطبيب"):
            self.assertIn(heading, body)
        self.assertEqual("تقويم التوعية الصحية" in body, bool(digest.awareness_days(self.issued)))
        self.assertIn("&lt;script&gt;", body)
        self.assertNotIn("<script>", body)
        self.assertIn(f'href="https://news.test/s{self.stories["cholera"]}/"', body)
        self.assertNotIn(f'https://news.test/s{self.stories["draft"]}/', body)
        self.assertTrue(body.startswith(f"<!--kg-card-begin: html--><p><strong>الأسبوع الوبائي {self.week[1]} لعام {self.week[0]}</strong>"))
        self.assertEqual(self.remote["title"], f"نشرة رادار صحة | الأسبوع الوبائي {self.week[1]} لعام {self.week[0]}")
        later = min(self.issued + timedelta(days=1), self.week[3] + timedelta(days=7))
        self.assertEqual(digest.build_digest(later)["status"], "delivered")
        self.assertEqual(self.posts(), 1)

    def test_ungrounded_model_output_never_reaches_ghost(self):
        ids = self.stories
        for change in ({"top_story_ids": [ids["old"]]}, {"top_story_ids": [ids["study"], ids["study"]]},
                       {"number": {"story_id": ids["study"], "figure": "25%", "caption": "رقم مختلق"}},
                       {"outbreaks": [{"story_id": ids["cholera"], "disease": "الكوليرا", "place": "عدن", "figure": "370 حالة"}]},
                       {"top_story_ids": []}, {"extra": "field"}):
            with self.subTest(change=change):
                self.model = {**self.model, **change}
                with self.assertRaises(ServiceError):
                    digest.build_digest(self.issued)
                with connect() as db:
                    row = db.execute("SELECT status,html,error FROM newsletter_digests").fetchone()
                self.assertEqual((row["status"], row["html"]), ("failed", None))
                self.assertNotIn("llm-secret", row["error"])
        self.assertEqual(self.posts(), 0)

    def test_ambiguous_creation_reconciles_or_blocks_without_duplicates(self):
        self.mode = "timeout-after"
        self.assertEqual(digest.build_digest(self.issued)["status"], "failed")
        self.mode = "ok"
        model_calls = sum(r.url.host == "model.test" for r in self.calls)
        row = digest.build_digest(self.issued)
        self.assertEqual((row["status"], self.posts()), ("delivered", 1))
        self.assertEqual(sum(r.url.host == "model.test" for r in self.calls), model_calls, "Saved issue is reused")
        with connect() as db:
            db.execute("TRUNCATE newsletter_digests")
        self.remote = None
        self.mode = "timeout-before"
        self.assertEqual(digest.build_digest(self.issued)["status"], "failed")
        self.mode = "ok"
        row = digest.build_digest(self.issued)
        self.assertEqual(row["status"], "blocked")
        self.assertIn("Uncertain", row["error"])
        self.assertEqual(self.posts(), 2)

    def test_preconditions_and_api(self):
        with patch.dict(os.environ, {"GHOST_PUBLISHING_ENABLED": "false"}), self.assertRaises(ServiceError):
            digest.build_digest()
        with patch.dict(os.environ, {"LLM_API_KEY": ""}), self.assertRaises(ServiceError):
            digest.build_digest()
        with connect() as db:
            db.execute("TRUNCATE newsletter_digests")
            db.execute("UPDATE newsletter_publications SET status='pending'")
        with self.assertRaisesRegex(ServiceError, "No delivered stories in the epidemiological week"):
            digest.build_digest()
        with connect() as db:
            db.execute("TRUNCATE newsletter_digests")
            db.execute("UPDATE newsletter_publications SET status='published'")
        with TestClient(app) as api:
            created = api.post("/api/digests")
            self.assertEqual(created.status_code, 200)
            self.assertEqual(created.json()["status"], "delivered")
            self.assertNotIn("html", created.json())
            self.assertEqual([item["id"] for item in api.get("/api/digests").json()], [created.json()["id"]])
            self.assertEqual(api.get("/api/status").json()["newsletter"], {"weekday": None, "epi_week_system": "mmwr",
                                                                         "timezone": "Asia/Riyadh"})
            self.assertEqual(created.json()["epi_week"], self.week[1])
            with patch.dict(os.environ, {"APP_TOKEN": "token"}):
                self.assertEqual(api.post("/api/digests").status_code, 401)

    def test_saudi_time_decides_the_week_of_undated_stories(self):
        start, end = self.week[2], self.week[3]
        # 22:30 UTC on the week's last Saturday is 01:30 Sunday in Riyadh: next week.
        late = self.story("خبر بعد منتصف الليل", "نص.", None, created=datetime.combine(end, datetime.min.time(), timezone.utc)
                          + timedelta(hours=22, minutes=30))
        # 21:30 UTC on the Saturday before the week is 00:30 Sunday in Riyadh: this week.
        early = self.story("خبر أول الأسبوع", "نص.", None, created=datetime.combine(start, datetime.min.time(), timezone.utc)
                           - timedelta(hours=2, minutes=30))
        with connect() as db:
            ids = {row["id"] for row in digest.stories_for(db, start, end)}
            self.assertIn(early, ids)
            self.assertNotIn(late, ids)
            with patch.dict(os.environ, {"NEWSROOM_TIMEZONE": "UTC"}):
                ids = {row["id"] for row in digest.stories_for(db, start, end)}
            self.assertIn(late, ids)
            self.assertNotIn(early, ids)
        for value in ("Mars/Olympus", "../etc/passwd"):
            with self.subTest(zone=value), patch.dict(os.environ, {"NEWSROOM_TIMEZONE": value}), self.assertRaises(ServiceError):
                digest.newsroom_timezone()
        with patch.dict(os.environ, {"NEWSROOM_TIMEZONE": ""}):
            self.assertEqual(digest.newsroom_timezone().key, "Asia/Riyadh")

    def test_schedule_runs_only_on_the_configured_weekday(self):
        today = digest.local_today()
        other = digest.WEEKDAYS[(today.weekday() + 1) % 7]
        with patch.dict(os.environ, {"NEWSLETTER_WEEKDAY": other}):
            digest.scheduled_digest()
        self.assertEqual(self.calls, [])
        with patch.dict(os.environ, {"NEWSLETTER_WEEKDAY": digest.WEEKDAYS[today.weekday()]}):
            digest.scheduled_digest()
            digest.scheduled_digest()
        self.assertEqual(self.posts(), 1)


def row_integration(row):
    with connect() as db:
        return db.execute("SELECT integration_id FROM newsletter_digests WHERE id=%s", (row["id"],)).fetchone()["integration_id"]
