"""Weekly newsletter drafts: grounded model output, one Ghost draft per week, safe reconciliation.

PYTHONPATH=backend TEST_DATABASE_URL=postgresql://... python -m unittest discover -s tests/newsletter -p test_digest.py -v
"""

import html
import json
import os
import re
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from newsletter import digest, physical, weekly_knowledge
from newsletter.app import app
from newsletter.db import connect, initialize
from newsletter.services import ServiceError


KEY = "a" * 24 + ":" + "b" * 64
REAL_CLIENT = httpx.Client


class CalendarTests(unittest.TestCase):
    def test_surveillance_history_uses_issued_snapshots_and_latest_story_identity(self):
        first = date(2026, 10, 4)
        story = {"id": 1, "headline": "خبر", "body": "10 حالات", "news_date": first.isoformat(),
                 "source_url": "https://who.test/old"}
        current = {**story, "body": "تحديث 12 حالة"}
        earlier = {**story, "id": 2}
        db = MagicMock()
        db.execute.return_value = [
            {"week_start": first - timedelta(days=7), "first_published_at": None,
             "selection_inputs": {"stories": [{**story, "id": 99}]}},
            {"week_start": first, "first_published_at": datetime(2026, 10, 11, tzinfo=timezone.utc),
             "selection_inputs": {"stories": [story, earlier]}},
            {"week_start": first + timedelta(days=7), "first_published_at": None,
             "selection_inputs": {"stories": [current]}},
        ]
        with patch.object(digest, "lookup", side_effect=[{"status": "draft"}, {"status": "published"}]) as lookup, \
                patch.object(digest, "connect"), \
                patch.object(digest, "publication_frozen", return_value=True) as remember:
            snapshot = digest.surveillance_inputs(db, [current], date(2026, 10, 18), date(2026, 10, 24))
        self.assertEqual(snapshot["start"], "2026-10-04")
        self.assertEqual(snapshot["end"], "2026-10-24")
        self.assertEqual(snapshot["stories"], [current, earlier])
        self.assertEqual(lookup.call_count, 2)
        remember.assert_called_once()
        self.assertIn("week_start<%s", db.execute.call_args.args[0])

    def test_surveillance_history_does_not_hide_missing_evidence_or_read_failure(self):
        db = MagicMock()
        db.execute.return_value = [{"week_start": date(2026, 10, 4),
                                    "first_published_at": datetime(2026, 10, 11, tzinfo=timezone.utc),
                                    "selection_inputs": None}]
        with self.assertRaisesRegex(ServiceError, "saved surveillance evidence"):
            digest.surveillance_inputs(db, [], date(2026, 10, 18), date(2026, 10, 24))
        db.execute.return_value[0]["first_published_at"] = None
        with patch.object(digest, "lookup", side_effect=digest.GhostError("unavailable")), self.assertRaises(ServiceError):
            digest.surveillance_inputs(db, [], date(2026, 10, 18), date(2026, 10, 24))

    def test_weekly_model_timeout_and_redirects_without_retry(self):
        calls = []

        def respond(request):
            calls.append(request)
            return httpx.Response(307, headers={"Location": "https://redirect-secret.test/"})

        with patch.dict(os.environ, {"LLM_BASE_URL": "https://model.test/v1", "LLM_API_KEY": "fixture",
                                     "LLM_MODEL": "fixture"}), patch("newsletter.digest.httpx.Client",
                side_effect=lambda **kwargs: REAL_CLIENT(transport=httpx.MockTransport(respond), **kwargs)):
            with self.assertRaises(ServiceError):
                digest.generate_digest([{"id": 1, "topic": "صحة", "headline": "خبر", "body": "نص"}], dictionaries={})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].extensions["timeout"], {"connect": 30, "read": 300, "write": 30, "pool": 30})

    def test_weekly_model_failures_report_only_safe_metadata(self):
        secrets = ("endpoint-secret", "key-secret", "body-secret", "prompt-secret", "exception-secret")
        for category, status in (("ReadTimeout", None), ("ConnectError", None), ("RemoteProtocolError", None),
                                 ("InvalidURL", None), ("HTTPStatusError", 429), ("HTTPStatusError", 503)):
            calls = []

            def respond(request):
                calls.append(request)
                if status:
                    if status == 503:
                        raise httpx.HTTPStatusError("exception-secret body-secret", request=request,
                            response=httpx.Response(status, text="body-secret", request=request))
                    return httpx.Response(status, text="body-secret")
                if category == "InvalidURL":
                    raise httpx.InvalidURL("exception-secret")
                raise getattr(httpx, category)("exception-secret " + str(request.url) + " body-secret", request=request)

            with self.subTest(category=category, status=status), patch.dict(os.environ, {
                    "LLM_BASE_URL": "https://endpoint-secret.test/v1", "LLM_API_KEY": "key-secret",
                    "LLM_MODEL": "fixture"}), patch("newsletter.digest.httpx.Client",
                    side_effect=lambda **kwargs: REAL_CLIENT(transport=httpx.MockTransport(respond), **kwargs)), \
                    self.assertLogs(level="WARNING") as logs:
                with self.assertRaises(ServiceError) as raised:
                    digest.generate_digest([{"id": 1, "topic": "صحة", "headline": "خبر", "body": "prompt-secret"}], dictionaries={})
            self.assertEqual(len(calls), 1)
            error = str(raised.exception)
            self.assertTrue(error.startswith("Model request failed"))
            self.assertIn(category, error)
            self.assertIn(category, "\n".join(logs.output))
            if status:
                self.assertIn(str(status), error)
                self.assertIn(str(status), "\n".join(logs.output))
            self.assertRegex("\n".join(logs.output), r"elapsed_ms=\d+")
            for record in logs.records:
                self.assertIsNone(record.exc_info)
            for secret in secrets:
                self.assertNotIn(secret, error + "\n".join(logs.output))

    def test_current_ghost_html_and_canonical_url_are_bounded(self):
        post = {"title": "عنوان محرر", "html": "<p>37 <strong>حالة</strong> &amp; متابعة</p>"
                "<script>999</script><style>888</style><template><p>777</p></template>"
                "<p>فقرة ثانية<br>سطر</p>", "url": "https://news.test/edited/"}
        with patch.dict(os.environ, {"GHOST_API_URL": "http://ghost:2368", "GHOST_PUBLIC_URL": "https://news.test",
                                     "GHOST_ADMIN_API_KEY": KEY}):
            content = digest.current_content(post)
            self.assertEqual(content["body"], "37 حالة & متابعة\n\nفقرة ثانية\nسطر")
            self.assertEqual(content["headline"], post["title"])
            for change in ({"title": " "}, {"title": "x" * 256}, {"title": None},
                           {"html": "<script>37 حالة</script>"}, {"html": "x" * (digest.MAX_HTML + 1)},
                           {"html": None},
                           *({"url": url} for url in ("https://other.test/a/", "http://news.test/a/",
                               "https://news.test/p/preview/", "https://news.test/a/?token=secret",
                               "https://news.test/a/#fragment", "https://user@news.test/a/",
                               "https://news.test/%2e%2e/a/", "https://news.test/a%0a/",
                               "https://news.test/a%5cb/", "https://news.test/"))):
                with self.subTest(change=change), self.assertRaises(ServiceError):
                    digest.current_content({**post, **change})

    def test_publication_filter_reads_all_candidates_and_fails_closed(self):
        rows = [{"id": i, "topic": "صحة", "source_title": "WHO", "source_url": "https://who.test/a/",
                 "source_published_at": None, "news_date": date(2026, 10, 4), "prediction": None,
                  "integration_id": uuid4(), "ghost_id": None} for i in range(4)]
        posts = [None, {"status": "draft"}, {"status": "scheduled"},
                 {"status": "published", "title": "محرر", "html": "<p>42 حالة</p>",
                  "url": "https://news.test/edited/"}]
        rows[3]["prediction"] = {"assessment_id": 7, "eligible": False}
        db = MagicMock()
        db.execute.return_value = iter(rows)
        with patch.dict(os.environ, {"GHOST_API_URL": "http://ghost:2368", "GHOST_PUBLIC_URL": "https://news.test",
                                     "GHOST_ADMIN_API_KEY": KEY}), \
                patch.object(digest, "lookup", side_effect=posts) as lookup:
            selected = digest.stories_for(db, date(2026, 10, 4), date(2026, 10, 10))
            self.assertEqual([s["id"] for s in selected], [3])
            self.assertEqual(selected[0]["news_date"], "2026-10-04")
            self.assertEqual(selected[0]["prediction"], {"assessment_id": 7, "eligible": False,
                "scope": "original_snapshot", "validates_current_ghost_content": False})
            self.assertEqual(lookup.call_count, 4)
            self.assertNotIn("LIMIT", db.execute.call_args.args[0].split("WHERE p.status")[1])
        db.execute.return_value = iter(rows)
        with patch.object(digest, "lookup", side_effect=digest.GhostError("unavailable")), self.assertRaises(ServiceError):
            digest.stories_for(db, date(2026, 10, 4), date(2026, 10, 10))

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
            story["body"] = "نص " * 600 + "42 حالة"
            output = {"intro": "مقدمة", "top_story_ids": [1],
                      "number": {"story_id": 1, "figure": "42", "caption": "42 حالة"}}
            self.assertEqual(digest.generate_digest([story], preferences).number.figure, "42")
            self.assertEqual(supplied[-1]["stories"][0]["body"], story["body"])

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

    def test_outbreak_country_rows_and_grounded_components(self):
        stories = [{"id": 1, "topic": "صحة", "headline": "خبر", "body": "حالات محتملة هذا الأسبوع: عدن 12 حالة وتعز 8 حالات",
                    "source_url": "https://who.test/one"},
                   {"id": 2, "topic": "صحة", "headline": "خبر آخر", "body": "10 حالات مؤكدة الشهر الماضي",
                    "source_url": "https://who.test/two"}]
        first = {"story_id": 1, "disease": "كوليرا", "place": "اليمن", "figure": "حالات محتملة هذا الأسبوع",
                 "components": [{"evidence": "عدن 12 حالة", "count": 12},
                                {"evidence": "تعز 8 حالات", "count": 8}]}
        second = {"story_id": 2, "disease": "حصبة", "place": "اليمن", "figure": "10 حالات مؤكدة الشهر الماضي"}
        output = {"intro": "مقدمة", "top_story_ids": [1], "outbreaks": [first, second]}

        def respond(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(output)}}]})

        with patch.dict(os.environ, {"LLM_BASE_URL": "http://model.test/v1", "LLM_API_KEY": "fixture", "LLM_MODEL": "fixture"}), \
                patch("newsletter.digest.httpx.Client", side_effect=lambda **kwargs: REAL_CLIENT(transport=httpx.MockTransport(respond), **kwargs)):
            model = digest.generate_digest(stories, dictionaries={})
            _, markup = digest.render_digest(stories, model, date(2026, 10, 11), digest.reporting_week(date(2026, 10, 11)))
            table = markup.split("<tbody>")[1].split("</tbody>")[0]
            self.assertEqual(table.count("<tr>"), 1)
            self.assertEqual(table.count("<td>"), 3)
            cells = re.findall(r"<td>(.*?)</td>", table, re.S)
            printed = [physical.plain(cell) for cell in cells]
            self.assertEqual(printed[1], "اليمن")
            self.assertIn("كوليرا\nحصبة", printed[0])
            self.assertIn("= 20\n10 حالات مؤكدة الشهر الماضي", printed[2])
            for text in ("اليمن", "كوليرا", "حصبة", "حالات محتملة هذا الأسبوع", "عدن 12 حالة", "تعز 8 حالات", "= 20", "10 حالات مؤكدة الشهر الماضي", "https://who.test/one", "https://who.test/two"):
                self.assertIn(text, table)
            self.assertNotIn("= 30", table)
            for components in ([{"evidence": "عدن 12 حالة", "count": 2}, {"evidence": "تعز 8 حالات", "count": 8}],
                               [{"evidence": "عدن 12 حالة", "count": 12}] * 2,
                               [{"evidence": "عدن 12 حالة", "count": 12}, {"evidence": "مختلق 8 حالات", "count": 8}]):
                output["outbreaks"] = [{**first, "components": components}]
                with self.assertRaises(ServiceError):
                    digest.generate_digest(stories, dictionaries={})
            stories[0]["body"] = "حالات محتملة هذا الأسبوع: عدن 12 حالة مؤكدة وتعز 8 حالات"
            for quotes in (("عدن 12 حالة", "عدن 12 حالة مؤكدة"),
                           ("عدن 12 حالة مؤكدة", "عدن 12 حالة"),
                           ("عدن 12 حالة", "12 حالة مؤكدة")):
                output["outbreaks"] = [{**first, "components": [{"evidence": quote, "count": 12} for quote in quotes]}]
                with self.subTest(quotes=quotes), self.assertRaises(ServiceError):
                    digest.generate_digest(stories, dictionaries={})
            output["outbreaks"] = [first]
            self.assertEqual(len(digest.generate_digest(stories, dictionaries={}).outbreaks[0].components), 2)
            stories[0]["body"] += "، وعدن 12 حالة مؤكدة"
            output["outbreaks"] = [{**first, "components": [
                {"evidence": "عدن 12 حالة", "count": 12}, {"evidence": "12 حالة مؤكدة", "count": 12}]}]
            with self.assertRaises(ServiceError):
                digest.generate_digest(stories, dictionaries={})
            output["outbreaks"] = [second] * 7
            self.assertEqual(len(digest.generate_digest(stories, dictionaries={}).outbreaks), 7)
            output["outbreaks"] = [{**first, "components": []}, second]
            legacy = digest.generate_digest(stories, dictionaries={})
            _, markup = digest.render_digest(stories, legacy, date(2026, 10, 11), digest.reporting_week(date(2026, 10, 11)))
            self.assertNotIn("= 20", markup)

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

    def test_source_links_never_fall_back_to_canonical_or_unsafe_urls(self):
        for url in ("", "javascript:alert(1)", "https://user:secret@who.test/a", "http://localhost/a",
                    "http://127.0.0.1/a", "http://10.0.0.1/a", "http://[::1]/a", "http://ghost/a",
                    "https://who.test/a%0a", "https://who.test/a%5cb", "https://who.test:0/a"):
            with self.subTest(url=url):
                self.assertEqual(digest.link({"source_url": url, "publication_url": "http://private/p/secret/"}, "Title"), "Title")
        self.assertEqual(digest.link({"source_url": "https://who.test/a?x=1&y=2"}, "Title"),
                         '<a href="https://who.test/a?x=1&amp;y=2">Title</a>')

    def test_supporting_citations_are_escaped_without_limiting_complete_articles(self):
        stories = [{"id": i, "headline": f"Story {i}", "body": f"Full article {i}.",
                    "source_url": f"https://who.test/story/{i}", "ghost_status": "published"}
                   for i in range(45)]
        sections = {kind: {"body": f'{kind} <script>alert(1)</script> & evidence',
                           "source_title": 'Official <source> & "title"',
                           "source_url": f"https://who.int/{kind}?x=1&y=2"}
                    for kind in weekly_knowledge.KINDS}
        _, markup = digest.render_digest(stories, digest.DigestInput(intro="Intro", top_story_ids=[0]),
            date(2026, 10, 11), digest.reporting_week(date(2026, 10, 11)), knowledge=sections)
        for section in sections.values():
            self.assertIn("<p>" + html.escape(section["body"]) + "</p>", markup)
            self.assertIn('<a href="' + html.escape(section["source_url"], quote=True) + '">' +
                          html.escape(section["source_title"]) + '</a>', markup)
        self.assertNotIn("<script>", markup)
        for story in stories:
            self.assertIn("<p>" + story["body"] + "</p>", markup)


class ImageReuseTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"GHOST_API_URL": "http://ghost:2368",
            "GHOST_PUBLIC_URL": "https://news.test", "GHOST_ADMIN_API_KEY": KEY})
        env.start()
        self.addCleanup(env.stop)
        self.row = {"id": 1, "topic": "صحة", "source_title": "WHO", "source_url": "https://who.test/a/",
            "source_published_at": None, "news_date": date(2026, 10, 4), "prediction": None,
            "integration_id": uuid4(), "ghost_id": None, "image_policy": "source-first-v1"}
        self.post = {"status": "published", "title": "خبر", "html": "<p>نص كامل</p>",
            "url": "https://news.test/edited/", "feature_image": "https://news.test/content/images/source.jpg",
            "feature_image_alt": 'صورة " onerror="alert(1)<img>',
            "feature_image_caption": '<a href="javascript:alert(1)">WHO &amp; فريق</a>'
                '<script>alert(2)</script><img src=x onerror="alert(3)">&lt;credit&gt;'}

    def selected(self, row=None, post=None):
        db = MagicMock()
        db.execute.return_value = iter([row or self.row])
        with patch.object(digest, "lookup", return_value=post or self.post), \
                patch("newsletter.publication.generate_image", side_effect=AssertionError("Never generate weekly images")), \
                patch.object(digest.httpx, "Client"):
            stories = digest.stories_for(db, date(2026, 10, 4), date(2026, 10, 10))
        self.assertIn("j.image_policy", db.execute.call_args.args[0])
        return stories

    def test_current_image_is_reused_once_with_escaped_attributes_and_plain_caption(self):
        stories = self.selected()
        self.assertEqual(stories[0]["feature_image"], self.post["feature_image"])
        self.assertEqual(stories[0]["feature_image_caption"], self.post["feature_image_caption"])
        with patch("newsletter.publication.generate_image", side_effect=AssertionError("Never generate weekly images")):
            _, markup = digest.render_digest(stories, digest.DigestInput(intro="مقدمة", top_story_ids=[1]),
                date(2026, 10, 11), digest.reporting_week(date(2026, 10, 11)))
        self.assertEqual(markup.count("<img "), 1)
        self.assertIn('</h3><figure><img src="' + self.post["feature_image"] + '"', markup)
        self.assertIn('alt="' + html.escape(self.post["feature_image_alt"], quote=True) + '"', markup)
        self.assertIn("<figcaption>WHO &amp; فريق&lt;credit&gt;</figcaption>", markup)
        for unsafe in ("<script", "<a href=\"javascript:", "<img src=x", "alert(2)", "alert(3)", "AI", "مولدة"):
            self.assertNotIn(unsafe, markup)

    def test_only_source_first_stories_reuse_images(self):
        for policy in (None, "", "legacy", "source-first-v2"):
            with self.subTest(policy=policy):
                stories = self.selected(row={**self.row, "image_policy": policy})
                self.assertNotIn("feature_image", stories[0])
                # Rendering frozen legacy inputs must not opt them in either.
                stories[0].update({k: self.post[k] for k in ("feature_image", "feature_image_alt", "feature_image_caption")})
                self.assertNotIn("<figure>", digest.article_section(stories))

    def test_absent_or_invalid_optional_image_keeps_complete_article(self):
        for value in (None, "", 42, {}, "javascript:alert(1)", "https://external.test/photo.jpg",
                      "https://news.test/photo.jpg", "https://news.test/content/images/a.jpg?token=secret",
                      'https://news.test/content/images/x.jpg" onerror="alert(1)',
                      "https://news.test/content/images/%2e%2e/x.jpg"):
            with self.subTest(value=value):
                stories = self.selected(post={**self.post, "feature_image": value})
                self.assertNotIn("feature_image", stories[0])
                markup = digest.article_section(stories)
                self.assertIn("<p>نص كامل</p>", markup)
                self.assertNotIn("<figure>", markup)
        stories = self.selected(post={**self.post, "feature_image_alt": None, "feature_image_caption": {}})
        markup = digest.article_section(stories)
        self.assertIn('alt=""', markup)
        self.assertNotIn("<figcaption>", markup)

    def test_editor_image_replacement_is_read_from_current_ghost(self):
        original = self.selected()[0]
        replacement = {**self.post, "feature_image": "https://news.test/content/images/editor.jpg",
            "feature_image_alt": "وصف محرر", "feature_image_caption": "حقوق المصدر"}
        current = self.selected(post=replacement)[0]
        self.assertEqual(current["feature_image"], replacement["feature_image"])
        self.assertIn(replacement["feature_image"], digest.article_section([current]))
        self.assertNotIn(original["feature_image"], digest.article_section([current]))

    def test_image_only_refresh_freezes_each_field_without_generation(self):
        original = self.selected()[0]
        for change in ({}, {"feature_image": "https://news.test/content/images/editor.jpg"},
                       {"feature_image_alt": "وصف جديد"}, {"feature_image_caption": "حقوق جديدة"},
                       {"feature_image": None}):
            with self.subTest(change=change):
                current = self.selected(post={**self.post, **change})[0]
                previous_section = digest.article_section([original])
                section = digest.article_section([current], 2)
                post = {"id": "a" * 24, "status": "draft", "html": previous_section,
                    "url": "https://news.test/weekly/", "updated_at": "2026-10-08T00:00:00Z",
                    "lexical": json.dumps({"root": {"children": [{"type": "html", "html": previous_section}]}})}
                row = {"id": 1, "week_start": date(2026, 10, 4), "pending_update": None,
                    "mutation_pending": False, "managed_html": previous_section, "revision": 1,
                    "selection_inputs": {"policy_version": digest.SELECTION_POLICY, "stories": [original]}}
                db = MagicMock()
                db.execute.return_value.fetchone.return_value = {"first_published_at": None}
                with patch.object(digest.httpx, "Client"), patch.object(digest, "lookup", return_value=post), \
                        patch.object(digest, "stories_for", return_value=[current]), \
                        patch.object(digest, "validate_post", side_effect=lambda value, _: value), \
                        patch.object(digest, "parsedate_to_datetime", return_value=datetime(2026, 10, 13, tzinfo=timezone.utc)), \
                        patch.object(digest, "request", side_effect=[[post], [{**post, "html": section}]]) as request, \
                        patch.object(digest, "generate_digest", side_effect=AssertionError("Never regenerate highlights")), \
                        patch("newsletter.publication.generate_image", side_effect=AssertionError("Never generate weekly images")):
                    digest.refresh_digest(db, row)
                if not change:
                    request.assert_not_called()
                    self.assertFalse(any("selection_inputs=%s" in call.args[0]
                                         for call in db.execute.call_args_list))
                    continue
                self.assertEqual([call.args[1] for call in request.call_args_list], ["GET", "PUT"])
                frozen = next(call.args[1][0].obj for call in db.execute.call_args_list
                              if "SET pending_update=%s" in call.args[0])
                self.assertEqual(frozen["inputs"]["stories"], [current])
                self.assertEqual(frozen["section"], section)
                self.assertEqual(frozen["revision"], 2)
                finished = next(call for call in db.execute.call_args_list
                                if "UPDATE newsletter_digests" in call.args[0] and "selection_inputs=%s" in call.args[0])
                self.assertIn("selection_inputs=%s", finished.args[0])
                self.assertEqual(finished.args[1][0].obj["stories"], [current])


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
            "APP_TOKEN": "", "EPINEWS_REQUIRE_AUTH": "false", "NEWSLETTER_WEEKDAY": "", "NEWSLETTER_EPI_WEEK": "mmwr",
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
        self.knowledge_patch = patch.object(weekly_knowledge, "prepare", return_value={})
        self.knowledge_patch.start()
        self.addCleanup(self.knowledge_patch.stop)
        self.surveillance_patch = patch.object(digest.surveillance, "prepare", return_value={"rows": []})
        self.prepare_surveillance = self.surveillance_patch.start()
        self.addCleanup(self.surveillance_patch.stop)
        with connect() as db:
            db.execute("TRUNCATE newsletter_sources,newsletter_columns,newsletter_state,newsletter_digests RESTART IDENTITY CASCADE")
        initialize()
        self.issued = digest.local_today()
        self.week = digest.reporting_week(self.issued)
        self.catalog = {"version": 1, "entries": [
            {"id": kind, "kind": kind, "body": "Curated editorial copy: " + kind,
             "source_title": "Curated source", "source_url": "https://who.int/" + kind,
             **({"months": [self.week[2].month]} if kind == "seasonal" else {}),
             **({"event_date": self.week[2].replace(year=2000).isoformat()} if kind == "history" else {})}
            for kind in weekly_knowledge.KINDS]}
        catalog_patch = patch.object(weekly_knowledge, "load_catalog", return_value=self.catalog)
        catalog_patch.start()
        self.addCleanup(catalog_patch.stop)
        inside = self.week[2] + timedelta(days=2)
        self.managed = {}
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
                       "top_story_ids": [ids["cholera"], ids["study"]],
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
            identity = uuid4()
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,status,ghost_status,publication_url,published_revision,delivered_at)
                VALUES (%s,%s,'published',%s,%s,1,now())""", (story, identity, ghost_status, f"https://news.test/s{story}/"))
            slug = "newsroom-" + str(identity)
            self.managed[slug] = {"id": uuid4().hex[:24], "title": headline,
                "html": "".join("<p>" + html.escape(p) + "</p>" for p in body.split("\n\n")),
                "url": f"https://news.test/s{story}/", "status": ghost_status,
                "updated_at": "2026-10-08T00:00:00.000Z",
                "tags": [{"id": uuid4().hex[:24], "name": "#" + slug, "slug": slug, "visibility": "internal"}]}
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
            if self.mode == "ghost-read-failure":
                return httpx.Response(503)
            if "filter" not in request.url.params:
                self.assertEqual(request.url.params["formats"], "html,lexical")
                document = {"root": {"type": "root", "children": [
                    {"type": "html", "version": 1, "html": self.remote["html"]},
                    {"type": "paragraph", "version": 1, "children": [
                        {"type": "text", "text": "Native editor text", "format": 1, "version": 1}]}]}}
                self.editor_document = document
                date_header = "Tue, 13 Oct 2026 00:00:00 GMT"
                if self.mode == "same-second":
                    self.native_reads = getattr(self, "native_reads", 0) + 1
                    if self.native_reads == 1:
                        self.remote["html"] += "<p>Same-second native note</p>"
                    else:
                        date_header = "Tue, 13 Oct 2026 00:00:01 GMT"
                return httpx.Response(200, headers={"Date": date_header},
                    json={"posts": [{**self.remote, "html": document["root"]["children"][0]["html"],
                                     "lexical": json.dumps(document)}]})
            slug = request.url.params["filter"].removeprefix("tag:")
            if slug in self.managed:
                return httpx.Response(200, json={"posts": [self.managed[slug]]})
            found = self.remote and any(t["slug"] == slug for t in self.remote["tags"])
            return httpx.Response(200, json={"posts": [self.remote] if found else []})
        if request.method == "PUT":
            data = json.loads(request.content)["posts"][0]
            self.assertEqual(request.url.path, "/ghost/api/admin/posts/" + self.remote["id"] + "/")
            self.assertEqual(set(data), {"lexical", "updated_at"})
            document = json.loads(data["lexical"])
            self.assertEqual(document["root"]["children"][1], self.editor_document["root"]["children"][1])
            if self.mode == "conflict":
                self.remote["html"] += "<p>Concurrent editor note</p>"
                self.remote["updated_at"] = "2026-10-09T00:00:00.000Z"
                return httpx.Response(409)
            self.assertEqual(data["updated_at"], self.remote["updated_at"])
            with connect() as db:
                frozen = db.execute("SELECT * FROM newsletter_digests").fetchone()
            self.assertTrue(frozen["mutation_pending"])
            self.assertEqual(frozen["pending_update"]["payload"], data)
            with self.assertRaisesRegex(ServiceError, "already running"):
                digest.build_digest(self.issued)
            if self.mode == "put-timeout-before":
                raise httpx.ReadTimeout("lost")
            self.remote.update(html=document["root"]["children"][0]["html"], updated_at="2026-10-10T00:00:00.000Z")
            if self.mode == "put-published-response":
                self.remote["status"] = "published"
            if self.mode == "put-timeout-after":
                raise httpx.ReadTimeout("lost")
            return httpx.Response(200, json={"posts": [self.remote]})
        self.assertEqual(request.method, "POST")
        if self.mode == "timeout-before":
            raise httpx.ReadTimeout("lost")
        data = json.loads(request.content)["posts"][0]
        self.assertIsNone(self.remote, "Duplicate POST")
        markup = json.loads(data["lexical"])["root"]["children"][0]["html"]
        self.remote = {**data, "html": "<!--kg-card-begin: html-->" + markup + "<!--kg-card-end: html-->",
                       "id": uuid4().hex[:24], "url": "https://news.test/p/preview/",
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

    def test_current_edits_and_later_publication_use_original_news_week(self):
        draft = next(p for p in self.managed.values() if p["title"] == "مسودة لم تُنشر")
        cholera = next(p for p in self.managed.values() if p["title"].startswith("الكوليرا"))
        study = next(p for p in self.managed.values() if p["title"].startswith("دراسة"))
        with connect() as db:
            candidates = digest.stories_for(db, self.week[2], self.week[3])
        self.assertNotIn(self.stories["draft"], {s["id"] for s in candidates})
        draft.update(status="published", title="عنوان بعد التحرير", html="<p>42 حالة مؤكدة.</p>",
                     url="https://news.test/now-public/", published_at=self.issued.isoformat())
        cholera["status"] = "draft"  # A delivered article may subsequently be unpublished.
        del self.managed[study["tags"][0]["slug"]]  # Deletion is not stale-text eligibility.
        self.model = {"intro": "مقدمة", "top_story_ids": [self.stories["draft"]],
                      "number": {"story_id": self.stories["draft"], "figure": "42", "caption": "عدد الحالات"}}
        row = digest.build_digest(self.issued)
        self.assertEqual(row["story_count"], 1)
        frozen = row["selection_inputs"]
        self.assertIn("cutoff", frozen)
        selected = frozen["stories"][0]
        self.assertEqual(selected["news_date"], self.week[3].isoformat())
        self.assertEqual(selected["source_published_at"], self.week[3].isoformat())
        self.assertEqual(selected["source_url"], "https://who.test/a")
        self.assertEqual(selected["headline"], "عنوان بعد التحرير")
        self.assertEqual(selected["body"], "42 حالة مؤكدة.")
        self.assertEqual(selected["ghost_status"], "published")
        self.assertIn('href="https://who.test/a"', row["html"])
        self.assertNotIn("https://news.test/now-public/", row["html"])
        self.assertEqual(digest.build_digest(self.issued)["revision"], row["revision"])
        self.assertEqual(self.posts(), 1)

    def test_surveillance_freezes_all_issued_history_beyond_highlights_and_reuses_result(self):
        old_start = self.week[2] - timedelta(days=14)
        historical = [{"id": 1000 + i, "headline": "خبر سابق", "body": "10 حالات",
                       "news_date": old_start.isoformat(), "source_url": f"https://who.test/old/{i}"}
                      for i in range(45)]
        with connect() as db:
            db.execute("""INSERT INTO newsletter_digests
                (week_start,integration_id,status,ghost_id,first_published_at,selection_inputs)
                VALUES (%s,%s,'delivered',%s,now(),%s)""",
                (old_start, uuid4(), "f" * 24, Jsonb({"stories": historical})))
        self.mode = "timeout-after"
        failed = digest.build_digest(self.issued)
        snapshot = failed["selection_inputs"]["surveillance"]
        self.assertEqual(snapshot["start"], old_start.isoformat())
        self.assertEqual(snapshot["end"], self.week[3].isoformat())
        self.assertEqual(len(snapshot["stories"]), 47)
        self.assertEqual(self.prepare_surveillance.call_args.args[0], snapshot["stories"])
        self.assertEqual(self.prepare_surveillance.call_args.args[1:3], (snapshot["start"], snapshot["end"]))
        self.assertEqual(self.supplied, {self.stories["cholera"], self.stories["study"]})
        self.assertEqual(failed["story_count"], 2, "History must not enter current weekly article membership")
        self.assertTrue(failed["mutation_pending"])
        self.mode = "ok"
        with patch.object(digest, "surveillance_inputs", side_effect=AssertionError("Frozen history must be reused")):
            retried = digest.build_digest(self.issued)
        self.assertEqual(retried["selection_inputs"]["surveillance"], snapshot)
        self.assertEqual(self.prepare_surveillance.call_count, 1)
        self.assertEqual(self.posts(), 1)

    def test_surveillance_failure_preserves_frozen_inputs_before_provider_and_retries(self):
        self.prepare_surveillance.side_effect = ServiceError("Surveillance provider unavailable")
        with self.assertRaisesRegex(ServiceError, "Surveillance provider unavailable"):
            digest.build_digest(self.issued)
        with connect() as db:
            frozen = db.execute("SELECT selection_inputs FROM newsletter_digests").fetchone()["selection_inputs"]
        self.assertEqual(len(frozen["surveillance"]["stories"]), 2)
        self.assertNotIn("rows", frozen["surveillance"])
        self.assertEqual(self.posts(), 0)
        self.prepare_surveillance.side_effect = None
        with patch.object(digest, "surveillance_inputs", side_effect=AssertionError("Reuse frozen history")):
            row = digest.build_digest(self.issued)
        snapshot = dict(row["selection_inputs"]["surveillance"])
        self.assertIn(digest.SURVEILLANCE_BEGIN, snapshot.pop("html"))
        self.assertEqual(snapshot, {**frozen["surveillance"], "rows": []})
        self.assertEqual(row["status"], "delivered")

    def test_surveillance_remembers_published_manual_issue_after_unpublishing(self):
        start = self.week[2] - timedelta(days=7)
        identity = uuid4()
        slug = "newsroom-" + str(identity)
        saved = {"id": 901, "headline": "سابق", "body": "10 حالات", "news_date": start.isoformat(),
                 "source_url": "https://who.test/old"}
        self.managed[slug] = {**next(iter(self.managed.values())), "id": "e" * 24,
                             "tags": [{"id": "d" * 24, "name": "#" + slug, "slug": slug,
                                       "visibility": "internal"}], "status": "published"}
        with connect() as db:
            db.execute("""INSERT INTO newsletter_digests
                (week_start,integration_id,status,ghost_id,selection_inputs)
                VALUES (%s,%s,'delivered',%s,%s)""",
                (start, identity, "e" * 24, Jsonb({"stories": [saved], "weekly_editor": {"state": "converted"}})))
            snapshot = digest.surveillance_inputs(db, [], self.week[2], self.week[3])
            self.assertIsNotNone(db.execute("SELECT first_published_at FROM newsletter_digests").fetchone()["first_published_at"])
        self.managed[slug]["status"] = "draft"
        with connect() as db, patch.object(digest, "lookup", side_effect=AssertionError("Publication was remembered")):
            self.assertEqual(digest.surveillance_inputs(db, [], self.week[2], self.week[3]), snapshot)

    def test_pre_surveillance_retry_preserves_legacy_table_without_collecting_history(self):
        self.mode = "model-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        legacy = {k: v for k, v in self.frozen.items() if k != "surveillance"}
        with connect() as db:
            db.execute("UPDATE newsletter_digests SET selection_inputs=%s", (Jsonb(legacy),))
        self.mode = "ok"
        with patch.object(digest, "surveillance_inputs", side_effect=AssertionError("Legacy history must not change")), \
                patch.object(digest.surveillance, "prepare", side_effect=AssertionError("No legacy extraction")):
            row = digest.build_digest(self.issued)
        self.assertEqual(row["selection_inputs"], legacy)
        self.assertIn("<th>المكان</th>", row["html"])
        self.assertNotIn(digest.SURVEILLANCE_BEGIN, row["html"])

    def test_surveillance_publication_observation_survives_later_selection_failure(self):
        start = self.week[2] - timedelta(days=14)
        identity = uuid4()
        slug = "newsroom-" + str(identity)
        saved = {"id": 901, "headline": "سابق", "body": "10 حالات", "news_date": start.isoformat(),
                 "source_url": "https://who.test/old"}
        self.managed[slug] = {**next(iter(self.managed.values())), "id": "e" * 24,
                             "tags": [{"id": "d" * 24, "name": "#" + slug, "slug": slug,
                                       "visibility": "internal"}], "status": "published"}
        with connect() as db:
            db.execute("""INSERT INTO newsletter_digests
                (week_start,integration_id,status,ghost_id,selection_inputs)
                VALUES (%s,%s,'delivered',%s,%s)""", (start, identity, "e" * 24, Jsonb({"stories": [saved]})))
            db.execute("""INSERT INTO newsletter_digests
                (week_start,integration_id,status,ghost_id,first_published_at)
                VALUES (%s,%s,'delivered',%s,now())""", (start + timedelta(days=7), uuid4(), "f" * 24))
        with self.assertRaisesRegex(ServiceError, "saved surveillance evidence"):
            digest.build_digest(self.issued)
        with connect() as db:
            self.assertIsNotNone(db.execute("SELECT first_published_at FROM newsletter_digests WHERE week_start=%s",
                                           (start,)).fetchone()["first_published_at"])
            db.execute("UPDATE newsletter_digests SET selection_inputs=%s WHERE ghost_id=%s",
                       (Jsonb({"stories": []}), "f" * 24))
        self.managed[slug]["status"] = "draft"
        row = digest.build_digest(self.issued)
        self.assertEqual(row["selection_inputs"]["surveillance"]["start"], start.isoformat())
        self.assertIn(saved, row["selection_inputs"]["surveillance"]["stories"])

    def test_surveillance_late_approval_updates_table_and_reconciles_lost_response(self):
        self.prepare_surveillance.side_effect = lambda stories, *args, **kwargs: {
            "rows": [{"place": "اليمن", "disease": "الكوليرا",
                      "figure": "37 حالة" if len(stories) == 2 else "49 حالة"}]}
        original = digest.build_digest(self.issued)
        old_html = original["selection_inputs"]["surveillance"]["html"]
        self.approve_late()
        self.mode = "put-timeout-after"
        failed = digest.build_digest(self.issued)
        self.assertTrue(failed["mutation_pending"])
        pending = failed["pending_update"]
        self.assertEqual(len(pending["inputs"]["surveillance"]["stories"]), 3)
        self.assertIn("49 حالة", pending["surveillance"]["section"])
        self.assertIn(pending["surveillance"]["section"], self.remote["html"])
        self.assertNotIn(old_html, self.remote["html"])
        self.mode = "ok"
        with patch.object(digest.surveillance, "prepare", side_effect=AssertionError("Reconcile only")):
            row = digest.build_digest(self.issued)
        self.assertIsNone(row["pending_update"])
        self.assertEqual(row["selection_inputs"]["surveillance"], pending["inputs"]["surveillance"])
        self.assertEqual((self.posts(), self.puts()), (1, 1))

    def test_surveillance_refresh_failure_reuses_durable_pending_evidence(self):
        original = digest.build_digest(self.issued)
        self.approve_late()

        def unavailable(*args, **kwargs):
            with connect() as db:
                pending = db.execute("SELECT pending_update FROM newsletter_digests").fetchone()["pending_update"]
            self.assertEqual(len(pending["inputs"]["surveillance"]["stories"]), 3)
            self.assertNotIn("rows", pending["inputs"]["surveillance"])
            raise ServiceError("Extraction unavailable")

        self.prepare_surveillance.side_effect = unavailable
        failed = digest.build_digest(self.issued)
        self.assertIsNotNone(failed["pending_update"])
        self.assertFalse(failed["mutation_pending"])
        self.assertEqual(self.puts(), 0)
        self.assertEqual(failed["selection_inputs"], original["selection_inputs"])
        self.prepare_surveillance.side_effect = None
        with patch.object(digest, "stories_for", side_effect=AssertionError("Reuse pending evidence")), \
                patch.object(digest, "surveillance_inputs", side_effect=AssertionError("Reuse pending history")):
            row = digest.build_digest(self.issued)
        self.assertEqual(row["status"], "delivered")
        self.assertEqual(len(row["selection_inputs"]["surveillance"]["stories"]), 3)
        self.assertNotIn("previous", row["selection_inputs"]["surveillance"])

    def test_surveillance_advisory_changes_do_not_extract_or_rewrite(self):
        original = digest.build_digest(self.issued)
        self.prediction(self.stories["cholera"])
        with patch.object(digest.surveillance, "prepare", side_effect=AssertionError("Advisory-only change")):
            row = digest.build_digest(self.issued)
        self.assertEqual(row["revision"], original["revision"])
        self.assertEqual(row["selection_inputs"], original["selection_inputs"])
        self.assertEqual(self.puts(), 0)

    def test_surveillance_duplicate_markers_block_refresh_and_uncertain_reconciliation(self):
        original = digest.build_digest(self.issued)
        old_table = original["selection_inputs"]["surveillance"]["html"]
        self.remote["html"] += old_table
        self.approve_late()
        blocked = digest.build_digest(self.issued)
        self.assertEqual(blocked["status"], "blocked")
        self.assertIn("duplicated", blocked["error"])
        self.assertEqual(self.puts(), 0)
        self.remote["html"] = self.remote["html"][:-len(old_table)]
        self.mode = "put-timeout-after"
        failed = digest.build_digest(self.issued)
        self.assertTrue(failed["mutation_pending"])
        new_table = failed["pending_update"]["surveillance"]["section"]
        self.remote["html"] += new_table
        self.mode = "ok"
        unreconciled = digest.build_digest(self.issued)
        self.assertTrue(unreconciled["mutation_pending"])
        self.assertEqual(unreconciled["revision"], original["revision"])
        self.assertEqual(self.puts(), 1)
        self.remote["html"] = self.remote["html"][:-len(new_table)]
        self.assertEqual(digest.build_digest(self.issued)["revision"], original["revision"] + 1)

    def test_source_first_image_is_frozen_reconciled_and_refreshed_without_generation(self):
        story_id = self.stories["cholera"]
        with connect() as db:
            db.execute("""UPDATE newsletter_jobs SET image_policy='source-first-v1'
                WHERE id=(SELECT job_id FROM newsletter_stories WHERE id=%s)""", (story_id,))
        post = next(p for p in self.managed.values() if p["title"].startswith("الكوليرا"))
        original_url = "https://news.test/content/images/source.jpg"
        post.update(feature_image=original_url, feature_image_alt="وصف المصدر",
                    feature_image_caption='<a href="https://who.test/">حقوق المصدر</a>')
        # A legacy article's current image must not be silently adopted.
        study = next(p for p in self.managed.values() if p["title"].startswith("دراسة"))
        study["feature_image"] = "https://news.test/content/images/legacy.jpg"
        with patch("newsletter.publication.generate_image", side_effect=AssertionError("Never generate weekly images")):
            self.mode = "timeout-after"
            failed = digest.build_digest(self.issued)
            self.assertTrue(failed["mutation_pending"])
            selected = next(s for s in failed["selection_inputs"]["stories"] if s["id"] == story_id)
            self.assertEqual(selected["feature_image"], original_url)
            self.assertEqual(selected["feature_image_caption"], post["feature_image_caption"])
            replacement = "https://news.test/content/images/editor.jpg"
            post.update(feature_image=replacement, feature_image_alt="وصف محرر", feature_image_caption="حقوق جديدة")
            self.mode = "ok"
            resumed = digest.build_digest(self.issued)
            self.assertEqual(resumed["selection_inputs"], failed["selection_inputs"])
            self.assertIn(original_url, resumed["html"])
            self.assertNotIn(replacement, resumed["html"])
            updated = digest.build_digest(self.issued)
            self.assertEqual((updated["revision"], self.posts(), self.puts()), (2, 1, 1))
            self.assertIn(replacement, updated["managed_html"])
            self.assertNotIn(original_url, updated["managed_html"])
            self.assertNotIn(study["feature_image"], updated["managed_html"])
            frozen = next(s for s in updated["selection_inputs"]["stories"] if s["id"] == story_id)
            for key in ("feature_image", "feature_image_alt", "feature_image_caption"):
                self.assertEqual(frozen[key], post[key])
            digest.build_digest(self.issued)
            self.assertEqual((self.posts(), self.puts(), len(self.selection_requests)), (1, 1, 1))

    def test_ghost_read_errors_fail_without_freezing_or_generating(self):
        self.mode = "ghost-read-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        with connect() as db:
            row = db.execute("SELECT * FROM newsletter_digests").fetchone()
        self.assertEqual(row["status"], "failed")
        self.assertIsNone(row["selection_inputs"])
        self.assertIsNone(row["html"])
        self.assertEqual(self.selection_requests, [])
        self.assertEqual(self.posts(), 0)
        self.mode = "ok"
        self.assertEqual(digest.build_digest(self.issued)["status"], "delivered")

    def test_corrected_ghost_figures_replace_saved_snapshot_grounding(self):
        cholera = next(p for p in self.managed.values() if p["title"].startswith("الكوليرا"))
        cholera["html"] = "<p>أكدت السلطات 42 حالة كوليرا في عدن.</p>"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)  # Model's original 37 is no longer grounded.
        self.assertEqual(self.posts(), 0)
        self.model["outbreaks"][0]["figure"] = "42 حالة"
        cholera["html"] = "<p>تعديل لاحق 99 حالة.</p>"
        row = digest.build_digest(self.issued)
        self.assertIn("42 حالة", row["html"])
        self.assertNotIn("37 حالة", row["html"])
        self.assertNotIn("99 حالة", row["html"])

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
        self.assertEqual(row["story_count"], 2, "Downrank/ineligible predictions never remove published stories")
        self.assertEqual(predictions[self.stories["cholera"]]["scope"], "original_snapshot")
        self.assertFalse(predictions[self.stories["cholera"]]["validates_current_ghost_content"])
        self.assertIn(self.stories["cholera"], self.supplied)

    def test_provider_failure_reuses_committed_selection_inputs(self):
        self.feedback(self.stories["old"], "like", "نص التفضيل الأصلي")
        self.prediction(self.stories["cholera"])
        self.mode = "model-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        self.assertEqual(self.posts(), 0)
        original = self.selection_requests[0]
        self.assertEqual(self.frozen["policy_version"], digest.SELECTION_POLICY)
        self.assertEqual(self.frozen["editorial_dictionaries"], digest.load_dictionaries())
        self.assertEqual(original["editorial_dictionaries"], self.frozen["editorial_dictionaries"])
        with connect() as db:
            db.execute("UPDATE newsletter_stories SET body='نص تغير بعد الفشل' WHERE id=%s", (self.stories["cholera"],))
        self.feedback(self.stories["old"], "clear")
        self.prediction(self.stories["cholera"])
        self.story("خبر وصل لاحقًا", "نص جديد", self.week[2])
        self.managed.clear()  # Even deletion/unpublication after freezing must not change retry inputs.
        self.mode = "ok"
        with patch("newsletter.digest.stories_for", side_effect=AssertionError("Frozen stories must be reused")), \
                patch("newsletter.digest.preference_examples", side_effect=AssertionError("Frozen labels must be reused")), \
                patch("newsletter.digest.load_dictionaries", side_effect=AssertionError("Frozen dictionaries must be reused")):
            row = digest.build_digest(self.issued)
        self.assertEqual(self.selection_requests[1], original)
        self.assertEqual(row["selection_inputs"], self.frozen)
        self.assertIn("37 حالة", row["html"])
        self.assertNotIn("نص تغير بعد الفشل", row["html"])
        self.assertEqual(self.posts(), 1)

    def test_fresh_preparation_uses_curated_content_without_acquisition(self):
        with patch.object(weekly_knowledge, "prepare", side_effect=AssertionError("No acquisition")) as prepare, \
                patch.object(weekly_knowledge, "model_json", side_effect=AssertionError("No discovery")) as provider, \
                patch.object(weekly_knowledge, "render_page", side_effect=AssertionError("No fetch")) as fetch:
            row = digest.build_digest(self.issued)
        for mock in (prepare, provider, fetch):
            mock.assert_not_called()
        frozen = row["selection_inputs"]["knowledge"]
        self.assertEqual(frozen["policy_version"], weekly_knowledge.CURATED_POLICY)
        self.assertEqual(set(frozen["sections"]), set(weekly_knowledge.KINDS))
        for kind, section in frozen["sections"].items():
            self.assertIn(section["body"], row["html"])
            self.assertIn(section["source_url"], row["html"])
            self.assertEqual(frozen["rotation"][kind], [section["id"]])
        self.assertEqual((row["status"], row["story_count"], self.posts()), ("delivered", 2, 1))

    def test_saved_knowledge_is_preserved_but_not_used_on_failed_issue_retry(self):
        self.mode = "model-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        original = self.frozen
        sources = {kind: [f"https://who.int/{kind}"] for kind in weekly_knowledge.KINDS}
        sections = {kind: {"body": "Saved supporting content: " + kind,
                           "source_title": "Saved supporting source", "source_url": sources[kind][0]}
                    for kind in weekly_knowledge.KINDS}
        for complete in (False, True):
            with self.subTest(sections_complete=complete):
                knowledge = {"sources": sources, "captures": {
                    kind: [{"url": sources[kind][0], "title": kind, "text": "Saved capture"}]
                    for kind in (weekly_knowledge.KINDS if complete else weekly_knowledge.KINDS[:1])},
                    "sections": sections if complete else None}
                frozen = {**original, "knowledge": knowledge}
                with connect() as db:
                    db.execute("""UPDATE newsletter_digests SET selection_inputs=%s,status='failed',
                        html=NULL,managed_html=NULL,ghost_id=NULL,mutation_pending=false""", (Jsonb(frozen),))
                self.remote = None
                self.calls.clear()
                self.mode = "ok"
                with patch.object(weekly_knowledge, "prepare", side_effect=AssertionError("No acquisition")) as prepare, \
                        patch.object(weekly_knowledge, "model_json", side_effect=AssertionError("No discovery")) as provider, \
                        patch.object(weekly_knowledge, "render_page", side_effect=AssertionError("No fetch")) as fetch, \
                        patch.object(digest, "stories_for", side_effect=AssertionError("Reuse frozen stories")), \
                        patch.object(digest, "render_digest", wraps=digest.render_digest) as render:
                    row = digest.build_digest(self.issued)
                for mock in (prepare, provider, fetch):
                    mock.assert_not_called()
                render.assert_called_once()
                self.assertEqual(render.call_args.args[0], original["stories"])
                self.assertLessEqual(len(render.call_args.args), 5)
                self.assertIsNone(render.call_args.kwargs.get("knowledge"))
                self.assertEqual(row["selection_inputs"], frozen)
                self.assertEqual((row["status"], row["story_count"], self.posts()), ("delivered", 2, 1))
                self.assertEqual(self.remote["status"], "draft")
                for section in sections.values():
                    self.assertNotIn(section["body"], row["html"])
                    self.assertNotIn(section["source_url"], row["html"])

    def test_curated_snapshot_commits_before_provider_and_survives_catalog_edits_on_retry(self):
        self.mode = "model-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        frozen = self.frozen
        self.assertEqual(frozen["knowledge"]["sections"]["medical"], self.catalog["entries"][0])
        self.catalog["entries"][0] = {**self.catalog["entries"][0], "body": "Changed catalog copy"}
        self.mode = "ok"
        with patch.object(weekly_knowledge, "load_catalog", side_effect=AssertionError("Frozen catalog")), \
                patch.object(digest, "select_curated", side_effect=AssertionError("No reselection")):
            row = digest.build_digest(self.issued)
        self.assertEqual(row["selection_inputs"], frozen)
        self.assertIn(frozen["knowledge"]["sections"]["medical"]["body"], row["html"])
        self.assertNotIn("Changed catalog copy", row["html"])

    def test_rotation_is_reserved_by_failed_preparations_in_selection_order_not_week_order(self):
        self.catalog["entries"] = [{**self.catalog["entries"][0], "id": "medical-" + str(i)}
                                   for i in range(3)]
        self.mode = "model-failure"
        selected = []
        with patch.object(weekly_knowledge.random, "choice", side_effect=lambda pool: pool[0]):
            with self.assertRaises(ServiceError):
                digest.build_digest(self.issued)
            frozen_stories = self.frozen["stories"]
            selected.append(self.frozen["knowledge"]["sections"]["medical"]["id"])
            for delta in (-14, 7, -7):
                with patch.object(digest, "stories_for", return_value=frozen_stories), \
                        patch.object(digest, "generate_digest", side_effect=ServiceError("Provider unavailable")), \
                        self.assertRaises(ServiceError):
                    digest.build_digest(self.issued + timedelta(days=delta))
                start = digest.reporting_week(self.issued + timedelta(days=delta))[2]
                with connect() as db:
                    inputs = db.execute("SELECT selection_inputs FROM newsletter_digests WHERE week_start=%s",
                                        (start,)).fetchone()["selection_inputs"]
                    if delta == -14:
                        # Article refresh advances cutoff, but must not rewind supporting-content rotation.
                        db.execute("""UPDATE newsletter_digests SET selection_inputs=jsonb_set(selection_inputs,
                            '{cutoff}',to_jsonb('2099-01-01T00:00:00+00:00'::text)) WHERE week_start=%s""",
                            (self.week[2],))
                selected.append(inputs["knowledge"]["sections"]["medical"]["id"])
        self.assertEqual(selected, ["medical-0", "medical-1", "medical-2", "medical-0"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_digests").fetchone()["n"], 4)

    def test_curated_selection_uses_existing_global_preparation_lock(self):
        with connect() as other:
            other.execute("SELECT pg_advisory_lock(710305)")
            try:
                with patch.object(digest, "select_curated") as select, \
                        self.assertRaisesRegex(ServiceError, "already running"):
                    digest.build_digest(self.issued)
                select.assert_not_called()
                self.assertEqual(other.execute("SELECT count(*) AS n FROM newsletter_digests").fetchone()["n"], 0)
            finally:
                other.execute("SELECT pg_advisory_unlock(710305)")

    def test_curated_content_does_not_require_provider_configuration(self):
        with patch.object(digest, "llm_configured", return_value=False), \
                patch.object(digest, "generate_digest", side_effect=AssertionError("No provider")):
            row = digest.build_digest(self.issued)
        for item in row["selection_inputs"]["knowledge"]["sections"].values():
            self.assertIn(item["body"], row["html"])

    def test_prepared_html_with_saved_knowledge_is_preserved_on_retry(self):
        self.mode = "model-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        frozen = {**self.frozen, "knowledge": {"sources": None, "captures": {}, "sections": None}}
        markup = "<p>Previously prepared supporting content</p>"
        with connect() as db:
            db.execute("UPDATE newsletter_digests SET selection_inputs=%s,title='Prepared issue',html=%s",
                       (Jsonb(frozen), markup))
        self.mode = "ok"
        with patch.object(weekly_knowledge, "prepare", side_effect=AssertionError("No acquisition")), \
                patch.object(digest, "generate_digest", side_effect=AssertionError("Reuse prepared HTML")), \
                patch.object(digest, "render_digest", side_effect=AssertionError("Reuse prepared HTML")):
            row = digest.build_digest(self.issued)
        self.assertEqual((row["title"], row["html"]), ("Prepared issue", markup))
        self.assertIn(markup, self.remote["html"])
        self.assertEqual(row["selection_inputs"], frozen)
        self.assertEqual((row["status"], self.posts()), ("delivered", 1))

    def test_frozen_inputs_without_knowledge_do_not_acquire_supporting_sources(self):
        self.mode = "model-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        previous = dict(self.frozen)
        previous.pop("knowledge")
        self.assertNotIn("knowledge", previous)
        with connect() as db:
            db.execute("UPDATE newsletter_digests SET selection_inputs=%s", (Jsonb(previous),))
        self.knowledge_patch.stop()
        self.mode = "ok"
        with patch.object(weekly_knowledge, "prepare", side_effect=AssertionError("No legacy acquisition")), \
                patch.object(weekly_knowledge, "model_json", side_effect=AssertionError("No discovery")), \
                patch.object(weekly_knowledge, "render_page", side_effect=AssertionError("No fetch")):
            row = digest.build_digest(self.issued)
        self.assertEqual(row["selection_inputs"], previous)
        self.assertEqual(row["status"], "delivered")

    def test_pre_dictionary_selection_retry_does_not_load_new_conventions(self):
        self.mode = "model-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        previous = dict(self.frozen)
        previous.pop("editorial_dictionaries")
        with connect() as db:
            db.execute("UPDATE newsletter_digests SET selection_inputs=%s", (Jsonb(previous),))
        self.mode = "ok"
        with patch("newsletter.digest.load_dictionaries", side_effect=AssertionError("Preserve previous inputs")):
            row = digest.build_digest(self.issued)
        self.assertEqual(row["selection_inputs"], previous)
        self.assertEqual(self.selection_requests[-1]["editorial_dictionaries"], {})

    def test_legacy_frozen_stale_or_draft_inputs_never_generate_or_create(self):
        self.mode = "model-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        original = self.frozen
        for story_id in (self.stories["cholera"], self.stories["draft"]):
            with self.subTest(story_id=story_id):
                legacy = {**original, "stories": [{**original["stories"][0], "id": story_id,
                          "body": "stale original snapshot", "ghost_status": "draft"}]}
                legacy.pop("policy_version", None)
                with connect() as db:
                    before = db.execute("""UPDATE newsletter_digests SET selection_inputs=%s
                        RETURNING *""", (Jsonb(legacy),)).fetchone()
                with patch("newsletter.digest.generate_digest", side_effect=AssertionError("Legacy input cannot generate")), \
                        patch("newsletter.digest.stories_for", side_effect=AssertionError("Never silently refreeze")):
                    row = digest.build_digest(self.issued)
                self.assertEqual(row["status"], "blocked")
                self.assertIn("Legacy newsletter", row["error"])
                self.assertEqual(row["selection_inputs"], legacy)
                self.assertEqual(row["integration_id"], before["integration_id"])
                self.assertEqual(row["mutation_pending"], before["mutation_pending"])
                self.assertEqual(self.posts(), 0)

    def test_legacy_rendered_issue_blocks_fresh_creation_and_preserves_identity(self):
        self.mode = "model-failure"
        with self.assertRaises(ServiceError):
            digest.build_digest(self.issued)
        with connect() as db:
            before = db.execute("""UPDATE newsletter_digests SET selection_inputs=NULL,
                title='Legacy title',html='<p>Stale draft snapshot</p>' RETURNING *""").fetchone()
        for _ in range(2):
            with patch("newsletter.digest.generate_digest", side_effect=AssertionError("Never regenerate legacy issue")):
                row = digest.build_digest(self.issued)
            self.assertEqual(row["status"], "blocked")
            for key in ("selection_inputs", "title", "html", "integration_id", "ghost_id", "mutation_pending"):
                self.assertEqual(row[key], before[key])
        self.assertEqual(self.posts(), 0)

    def test_legacy_frozen_uncertain_issue_reconciles_before_generation(self):
        self.mode = "timeout-after"
        row = digest.build_digest(self.issued)
        self.assertTrue(row["mutation_pending"])
        legacy = {**row["selection_inputs"]}
        legacy.pop("policy_version", None)
        with connect() as db:
            db.execute("UPDATE newsletter_digests SET selection_inputs=%s,html=NULL WHERE id=%s",
                       (Jsonb(legacy), row["id"]))
        self.mode = "ok"
        with patch("newsletter.digest.generate_digest", side_effect=AssertionError("Reconcile before generating")):
            resumed = digest.build_digest(self.issued)
        self.assertEqual(resumed["status"], "delivered")
        self.assertEqual(resumed["ghost_id"], self.remote["id"])
        self.assertEqual(resumed["selection_inputs"], legacy)
        self.assertIsNone(resumed["html"])
        self.assertFalse(resumed["mutation_pending"])
        self.assertEqual(self.posts(), 1)

    def test_legacy_uncertain_missing_issue_retains_write_barrier(self):
        self.mode = "timeout-before"
        row = digest.build_digest(self.issued)
        with connect() as db:
            db.execute("UPDATE newsletter_digests SET selection_inputs=NULL WHERE id=%s", (row["id"],))
        self.mode = "ok"
        resumed = digest.build_digest(self.issued)
        self.assertEqual(resumed["status"], "blocked")
        self.assertIn("Uncertain Ghost write", resumed["error"])
        self.assertTrue(resumed["mutation_pending"])
        self.assertEqual(resumed["integration_id"], row["integration_id"])
        self.assertEqual(resumed["html"], row["html"])
        self.assertEqual(self.posts(), 1)

    def test_legacy_known_identity_reconciles_without_write_and_never_recreates_if_missing(self):
        row = digest.build_digest(self.issued)
        with connect() as db:
            before = db.execute("""UPDATE newsletter_digests SET status='failed',selection_inputs=NULL,
                mutation_pending=false WHERE id=%s RETURNING *""", (row["id"],)).fetchone()
        with patch("newsletter.digest.generate_digest", side_effect=AssertionError("Reconcile existing identity")):
            resumed = digest.build_digest(self.issued)
        self.assertEqual(resumed["status"], "delivered")
        self.assertEqual(resumed["ghost_id"], before["ghost_id"])
        with connect() as db:
            db.execute("UPDATE newsletter_digests SET status='failed' WHERE id=%s", (row["id"],))
        self.remote = None
        resumed = digest.build_digest(self.issued)
        self.assertEqual(resumed["status"], "blocked")
        self.assertIn("identity not found", resumed["error"])
        self.assertEqual(resumed["ghost_id"], before["ghost_id"])
        self.assertEqual(resumed["integration_id"], before["integration_id"])
        self.assertEqual(self.posts(), 1)

    def test_delivered_legacy_issue_is_unchanged_without_ghost_read(self):
        row = digest.build_digest(self.issued)
        with connect() as db:
            legacy = db.execute("""UPDATE newsletter_digests SET selection_inputs=NULL
                WHERE id=%s RETURNING *""", (row["id"],)).fetchone()
        with patch("newsletter.digest.lookup", side_effect=AssertionError("Delivered legacy issues stay intact")), \
                patch("newsletter.digest.generate_digest", side_effect=AssertionError("Never regenerate")):
            self.assertEqual(digest.build_digest(self.issued), legacy)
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
        self.assertEqual((row["status"], row["story_count"], row["week_start"]), ("delivered", 2, self.week[2]))
        self.assertEqual((row["epi_year"], row["epi_week"], row["epi_system"]), (self.week[0], self.week[1], "mmwr"))
        self.assertEqual(self.supplied, {self.stories[key] for key in ("cholera", "study")})
        self.assertEqual(self.remote["status"], "draft")
        self.assertEqual([(t["slug"], t["visibility"]) for t in self.remote["tags"]],
                         [("newsroom-" + str(row_integration(row)), "internal"), ("weekly-newsletter", "public")])
        body = self.remote["html"]
        for heading in ("أبرز أخبار الأسبوع", "رصد الأوبئة", "رقم الأسبوع", "دراسة الأسبوع مبسّطة",
                        "معلومة طبية", "نصيحة موسمية", "في مثل هذا الاسبوع"):
            self.assertIn(heading, body)
        self.assertNotIn("لا تُغني عن استشارة الطبيب", body)
        self.assertEqual("تقويم التوعية الصحية" in body, bool(digest.awareness_days(self.issued)))
        self.assertIn("&lt;script&gt;", body)
        self.assertNotIn("<script>", body)
        self.assertIn('href="https://who.test/a"', body)
        self.assertNotIn(f'https://news.test/s{self.stories["draft"]}/', body)
        self.assertTrue(body.startswith(f"<!--kg-card-begin: html--><p><strong>الأسبوع الوبائي {self.week[1]} لعام {self.week[0]}</strong>"))
        self.assertEqual(self.remote["title"], f"نشرة رادار صحة | الأسبوع الوبائي {self.week[1]} لعام {self.week[0]}")
        later = min(self.issued + timedelta(days=1), self.week[3] + timedelta(days=7))
        self.assertEqual(digest.build_digest(later)["status"], "delivered")
        self.assertEqual(self.posts(), 1)

    def approve_late(self):
        post = next(p for p in self.managed.values() if p["title"] == "مسودة لم تُنشر")
        post.update(status="published", title="Late edited title", html="<p>Full first paragraph.</p><p>Full second paragraph.</p>",
                    published_at=self.issued.isoformat())
        return post

    def puts(self):
        return sum(r.method == "PUT" for r in self.calls)

    def test_all_articles_over_forty_include_full_text_without_model(self):
        body = "Complete text " * 1000 + "\n\nFinal paragraph."
        for index in range(45):
            self.story(f"Edited title {index}", body + str(index), self.week[2])
        with patch.dict(os.environ, {"LLM_API_KEY": ""}):
            row = digest.build_digest(self.issued)
        self.assertEqual(row["story_count"], 47)
        self.assertEqual(self.selection_requests, [])
        for index in range(45):
            self.assertIn(f"Edited title {index}", row["managed_html"])
            self.assertIn("<p>Final paragraph." + str(index) + "</p>", row["managed_html"])
        self.assertNotIn("https://news.test/", row["html"])
        self.assertEqual(row["managed_html"].count(digest.SECTION_BEGIN), 1)

    def test_bounded_highlights_do_not_bound_complete_articles(self):
        ids = [self.story(f"Extra {i}", f"Full article {i}.", self.week[2]) for i in range(45)]
        self.model = {"intro": "مقدمة", "top_story_ids": [ids[-1]]}
        row = digest.build_digest(self.issued)
        self.assertEqual(len(self.supplied), digest.MAX_HIGHLIGHTS)
        self.assertEqual(row["story_count"], 47)
        self.assertIn("Full article 0.", row["managed_html"])
        self.assertIn("37 حالة", row["managed_html"])

    def test_late_approval_updates_same_draft_issue_preserving_editor_content(self):
        original = digest.build_digest(self.issued)
        self.remote.update(url="https://news.test/weekly-issue/", title="Human issue title")
        self.remote["html"] = "<p>Human introduction</p>" + self.remote["html"] + "<p>Human advice</p>"
        for kind, item in original["selection_inputs"]["knowledge"]["sections"].items():
            self.remote["html"] = self.remote["html"].replace(item["body"], "Human supporting copy " + kind)
        self.approve_late()
        with patch.object(digest, "select_curated", side_effect=AssertionError("No refresh selection")):
            updated = digest.build_digest(self.issued)
        self.assertEqual(updated["selection_inputs"]["knowledge"], original["selection_inputs"]["knowledge"])
        for kind in weekly_knowledge.KINDS:
            self.assertIn("Human supporting copy " + kind, self.remote["html"])
        self.assertEqual((updated["story_count"], updated["revision"], self.posts(), self.puts()), (3, 2, 1, 1))
        self.assertEqual(updated["ghost_id"], original["ghost_id"])
        self.assertEqual(updated["integration_id"], original["integration_id"])
        self.assertEqual(self.remote["status"], "draft")
        self.assertEqual(self.remote["url"], "https://news.test/weekly-issue/")
        self.assertEqual(self.remote["title"], "Human issue title")
        for text in ("Human introduction", "Human advice", "Full first paragraph.", "Full second paragraph."):
            self.assertIn(text, self.remote["html"])
        self.assertEqual(self.remote["html"].count(digest.SECTION_BEGIN), 1)
        digest.build_digest(self.issued)
        self.assertEqual(self.puts(), 1)

    def test_publication_freezes_all_entrypoints_and_survives_unpublish_manual_edits_and_initialize(self):
        original = digest.build_digest(self.issued)
        self.remote.update(status="published", title="Human title", html="<p>Entirely human-edited issue</p>")
        self.approve_late()
        with patch.object(digest, "stories_for", side_effect=AssertionError("Published issue must not reselect")):
            frozen = digest.build_digest(self.issued)
            self.assertIsNotNone(frozen["first_published_at"])
            for status in ("draft", "scheduled", "published"):
                self.remote["status"] = status
                with self.subTest(status=status), connect() as db:
                    # Direct helpers must also honor the durable freeze with a stale row.
                    digest.refresh_digest(db, original)
                    digest.create_draft(db, original)
                    db.execute("UPDATE newsletter_digests SET updated_at=now()-interval '2 hours'")
                with patch.object(digest, "local_today", return_value=self.issued):
                    digest.scheduled_digest()
                    digest.scheduled_digest()
                with TestClient(app) as api:
                    self.assertEqual(api.post("/api/digests").status_code, 200)
                initialize()
                current = digest.build_digest(self.issued)
                self.assertEqual(current["first_published_at"], frozen["first_published_at"])
                for key in ("selection_inputs", "revision", "managed_html", "html", "story_count", "integration_id", "ghost_id"):
                    self.assertEqual(current[key], original[key])
                self.assertEqual(self.remote["html"], "<p>Entirely human-edited issue</p>")
                self.assertEqual(self.remote["title"], "Human title")
        self.assertEqual((self.posts(), self.puts()), (1, 0))
        self.remote = None
        with connect() as db:
            digest.create_draft(db, original)
        self.assertEqual((self.posts(), self.puts()), (1, 0))

    def test_scheduled_issue_refreshes_without_publication_freeze(self):
        digest.build_digest(self.issued)
        self.remote["status"] = "scheduled"
        self.approve_late()
        row = digest.build_digest(self.issued)
        self.assertIsNone(row["first_published_at"])
        self.assertEqual((row["revision"], row["story_count"], self.puts()), (2, 3, 1))
        self.assertEqual(self.remote["status"], "scheduled")

    def test_publication_during_final_read_cancels_pending_revision_and_never_retries_after_unpublish(self):
        digest.build_digest(self.issued)
        self.approve_late()
        lookup = digest.lookup

        def publish_after_lookup(client, row):
            post = dict(lookup(client, row))
            self.remote["status"] = "published"
            return post

        with patch.object(digest, "lookup", side_effect=publish_after_lookup):
            frozen = digest.build_digest(self.issued)
        self.assertIsNotNone(frozen["first_published_at"])
        self.assertIsNotNone(frozen["pending_update"])
        self.assertFalse(frozen["mutation_pending"])
        self.remote["status"] = "draft"
        current = digest.build_digest(self.issued)
        self.assertEqual(current["revision"], 1)
        self.assertEqual(current["pending_update"], frozen["pending_update"])
        self.assertEqual((self.posts(), self.puts()), (1, 0))

    def test_uncertain_update_reconciles_after_publication_but_unconfirmed_write_stays_held(self):
        for mode in ("put-timeout-after", "put-timeout-before"):
            with self.subTest(mode=mode):
                with connect() as db:
                    db.execute("TRUNCATE newsletter_digests CASCADE")
                self.remote = None
                self.mode = "ok"
                digest.build_digest(self.issued)
                article = next(p for p in self.managed.values() if p["title"].startswith("الكوليرا"))
                article["html"] += "<p>Changed article.</p>"
                self.mode = mode
                failed = digest.build_digest(self.issued)
                self.assertTrue(failed["mutation_pending"])
                self.mode = "ok"
                self.remote["status"] = "published"
                writes = self.puts()
                current = digest.build_digest(self.issued)
                self.assertIsNotNone(current["first_published_at"])
                self.remote["status"] = "draft"
                resumed = digest.build_digest(self.issued)
                if mode == "put-timeout-after":
                    self.assertEqual((resumed["revision"], resumed["status"]), (2, "delivered"))
                    self.assertIsNone(resumed["pending_update"])
                    self.assertFalse(resumed["mutation_pending"])
                else:
                    self.assertEqual(resumed["status"], "blocked")
                    self.assertEqual(resumed["pending_update"], failed["pending_update"])
                    self.assertTrue(resumed["mutation_pending"])
                self.assertEqual(self.puts(), writes)

    def test_ambiguous_creation_observed_published_freezes_before_unpublish(self):
        self.mode = "timeout-after"
        failed = digest.build_digest(self.issued)
        self.assertTrue(failed["mutation_pending"])
        self.remote["status"] = "published"
        self.mode = "ok"
        frozen = digest.build_digest(self.issued)
        self.assertIsNotNone(frozen["first_published_at"])
        self.assertFalse(frozen["mutation_pending"])
        self.remote["status"] = "draft"
        self.approve_late()
        self.assertEqual(digest.build_digest(self.issued)["revision"], 1)
        self.assertEqual((self.posts(), self.puts()), (1, 0))

    def test_publication_in_put_acknowledgement_is_durable_before_next_read(self):
        digest.build_digest(self.issued)
        self.approve_late()
        self.mode = "put-published-response"
        frozen = digest.build_digest(self.issued)
        self.assertEqual(frozen["revision"], 2)
        self.assertIsNotNone(frozen["first_published_at"])
        self.remote["status"] = "draft"
        self.mode = "ok"
        article = next(p for p in self.managed.values() if p["title"].startswith("الكوليرا"))
        article["html"] += "<p>Later article edit</p>"
        self.assertEqual(digest.build_digest(self.issued)["revision"], 2)
        self.assertEqual(self.puts(), 1)

    def test_freeze_column_migrates_existing_rows_without_inventing_publication(self):
        original = digest.build_digest(self.issued)
        with connect() as db:
            db.execute("ALTER TABLE newsletter_digests DROP COLUMN first_published_at")
        initialize()
        with connect() as db:
            migrated = db.execute("SELECT * FROM newsletter_digests").fetchone()
        self.assertIsNone(migrated.pop("first_published_at"))
        self.assertEqual(migrated, {key: value for key, value in original.items() if key != "first_published_at"})

    def test_uncertain_update_reconciles_frozen_revision_without_second_write(self):
        digest.build_digest(self.issued)
        post = self.approve_late()
        self.mode = "put-timeout-after"
        failed = digest.build_digest(self.issued)
        self.assertTrue(failed["mutation_pending"])
        self.assertIsNotNone(failed["pending_update"])
        post["html"] = "<p>Subsequent article edit</p>"
        self.remote["html"] += "<p>Subsequent issue edit</p>"
        self.mode = "ok"
        with patch.object(digest, "stories_for", side_effect=AssertionError("Reconcile before refreezing")):
            resumed = digest.build_digest(self.issued)
        self.assertEqual((resumed["status"], resumed["story_count"], resumed["revision"]), ("delivered", 3, 2))
        self.assertFalse(resumed["mutation_pending"])
        self.assertIsNone(resumed["pending_update"])
        self.assertIn("Full second paragraph.", resumed["managed_html"])
        self.assertIn("Subsequent issue edit", self.remote["html"])
        self.assertEqual((self.posts(), self.puts()), (1, 1))

    def test_uncertain_unconfirmed_update_never_resends_or_recreates(self):
        digest.build_digest(self.issued)
        self.approve_late()
        self.mode = "put-timeout-before"
        failed = digest.build_digest(self.issued)
        self.mode = "ok"
        for _ in range(2):
            row = digest.build_digest(self.issued)
            self.assertEqual(row["status"], "blocked")
            self.assertTrue(row["mutation_pending"])
            self.assertEqual(row["pending_update"], failed["pending_update"])
        self.assertEqual((self.posts(), self.puts()), (1, 1))

    def test_ghost_conflict_rebases_frozen_inputs_without_losing_concurrent_edit(self):
        digest.build_digest(self.issued)
        post = self.approve_late()
        self.mode = "conflict"
        rejected = digest.build_digest(self.issued)
        self.assertFalse(rejected["mutation_pending"])
        self.assertIsNotNone(rejected["pending_update"])
        post["html"] = "<p>Later source edit</p>"
        self.mode = "ok"
        row = digest.build_digest(self.issued)
        self.assertEqual(row["status"], "delivered")
        self.assertIn("Concurrent editor note", self.remote["html"])
        self.assertIn("Full second paragraph.", row["managed_html"])
        self.assertNotIn("Later source edit", row["managed_html"])
        self.assertEqual((self.posts(), self.puts()), (1, 2))

    def test_same_second_version_refetch_preserves_edits_before_put(self):
        digest.build_digest(self.issued)
        self.approve_late()
        self.remote["updated_at"] = "2026-10-13T00:00:00.000Z"
        self.mode = "same-second"
        with patch.object(digest.time, "sleep") as wait:
            row = digest.build_digest(self.issued)
        self.assertEqual(row["status"], "delivered")
        wait.assert_called_once_with(1.05)
        self.assertEqual(self.native_reads, 2)
        self.assertIn("Same-second native note", self.remote["html"])
        self.assertEqual(self.puts(), 1)

    def test_human_edits_inside_managed_section_and_duplicate_markers_block_updates(self):
        digest.build_digest(self.issued)
        self.approve_late()
        original = self.remote["html"]
        for markup in (original.replace("جميع أخبار الأسبوع", "Human edited heading"),
                       original + digest.SECTION_BEGIN + digest.SECTION_END):
            self.remote["html"] = markup
            row = digest.build_digest(self.issued)
            self.assertEqual(row["status"], "blocked")
            self.assertEqual(self.remote["html"], markup)
        self.assertEqual(self.puts(), 0)

    def test_worker_hook_refreshes_historical_issues_with_creation_disabled(self):
        digest.build_digest(self.issued)
        self.approve_late()
        with connect() as db:
            db.execute("UPDATE newsletter_digests SET updated_at=now()-interval '2 hours'")
        with patch.dict(os.environ, {"NEWSLETTER_WEEKDAY": "", "NEWSLETTER_EPI_WEEK": "iso"}), \
                patch.object(digest, "local_today", return_value=self.issued + timedelta(days=21)):
            digest.scheduled_digest()
        self.assertEqual((self.posts(), self.puts()), (1, 1))
        with connect() as db:
            row = db.execute("SELECT * FROM newsletter_digests").fetchone()
        self.assertEqual(row["story_count"], 3)
        self.assertEqual(row["epi_system"], "mmwr")

    def test_additive_migration_does_not_adopt_or_overwrite_existing_issue(self):
        original = digest.build_digest(self.issued)
        self.remote["html"] = "<p>Entirely human-managed legacy issue</p>"
        with connect() as db:
            db.execute("""ALTER TABLE newsletter_digests DROP COLUMN managed_html,
                DROP COLUMN revision,DROP COLUMN pending_update""")
        initialize()
        self.approve_late()
        with patch.object(digest, "lookup", side_effect=AssertionError("Legacy issue must not be adopted")):
            migrated = digest.build_digest(self.issued)
        self.assertEqual(migrated["ghost_id"], original["ghost_id"])
        self.assertEqual(migrated["integration_id"], original["integration_id"])
        self.assertIsNone(migrated["managed_html"])
        self.assertIsNone(migrated["pending_update"])
        self.assertEqual(self.remote["html"], "<p>Entirely human-managed legacy issue</p>")
        self.assertEqual((self.posts(), self.puts()), (1, 0))

    def test_deleted_issue_never_recreated_on_late_approval(self):
        original = digest.build_digest(self.issued)
        self.approve_late()
        self.remote = None
        row = digest.build_digest(self.issued)
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(row["ghost_id"], original["ghost_id"])
        self.assertEqual((self.posts(), self.puts()), (1, 0))

    def test_current_source_edits_refresh_full_text_without_changing_snapshots(self):
        digest.build_digest(self.issued)
        with connect() as db:
            original = db.execute("SELECT id,headline,body FROM newsletter_stories ORDER BY id").fetchall()
        post = next(p for p in self.managed.values() if p["title"].startswith("الكوليرا"))
        post.update(title="Current corrected title", html="<p>Corrected first paragraph.</p><p>Corrected final paragraph.</p>")
        row = digest.build_digest(self.issued)
        self.assertIn("Current corrected title", row["managed_html"])
        self.assertIn("Corrected final paragraph.", row["managed_html"])
        self.assertNotIn("37 حالة", row["managed_html"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT id,headline,body FROM newsletter_stories ORDER BY id").fetchall(), original)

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
            db.execute("TRUNCATE newsletter_digests CASCADE")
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
        with patch.dict(os.environ, {"LLM_API_KEY": ""}):
            self.assertEqual(digest.build_digest()["status"], "delivered")
        self.remote = None
        with connect() as db:
            db.execute("TRUNCATE newsletter_digests CASCADE")
            db.execute("UPDATE newsletter_publications SET status='pending'")
        with self.assertRaisesRegex(ServiceError, "No confirmed published Ghost stories in the epidemiological week"):
            digest.build_digest()
        with connect() as db:
            db.execute("TRUNCATE newsletter_digests CASCADE")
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
            with patch.dict(os.environ, {"EPINEWS_TIMEZONE": "UTC"}):
                ids = {row["id"] for row in digest.stories_for(db, start, end)}
            self.assertIn(late, ids)
            self.assertNotIn(early, ids)
        for value in ("Mars/Olympus", "../etc/passwd"):
            with self.subTest(zone=value), patch.dict(os.environ, {"EPINEWS_TIMEZONE": value}), self.assertRaises(ServiceError):
                digest.newsroom_timezone()
        with patch.dict(os.environ, {"EPINEWS_TIMEZONE": ""}):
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
