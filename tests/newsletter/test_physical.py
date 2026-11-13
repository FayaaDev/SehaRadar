"""Classic print editions: real SQL, actual API, synthetic Ghost/image/renderer I/O.

PYTHONPATH=backend TEST_DATABASE_URL=postgresql://... uv run --with-requirements backend/requirements.txt python -m unittest discover -s tests/newsletter -p test_physical.py -v
Or use check_physical_sql.py for an isolated native temporary cluster.
"""

import base64
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
import os
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx
import psycopg
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from newsletter import digest, physical
from newsletter.app import app
from newsletter.db import connect, initialize
from newsletter.services import ServiceError


REAL_CLIENT = httpx.Client
KEY = "a" * 24 + ":" + "b" * 64
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aMuoAAAAASUVORK5CYII=")
CHECKS = {"pages": 2, "fits": True, "layout_errors": []}


class CompositionTests(unittest.TestCase):
    def composition(self):
        return {"title": "Weekly", "year": 2026, "week": 41, "date_label": "11–17 October", "opening": "Saved opening"}

    def test_strict_payloads_reject_coercion_extra_keys_and_duplicate_slots_or_ids(self):
        article = {"id": 1, "slot": "front-lead"}
        for change in ({"year": True}, {"week": "41"}, {"week": 54}, {"layout": "other"},
                       {"unknown": "ignored?"}, {"title": "bad\x00copy"}, {"title": "bad\ud800copy"},
                       {"articles": [article, {"id": 2, "slot": "front-lead"}]},
                       {"articles": [article, {"id": 1, "slot": "back-main"}]},
                       {"articles": [{"id": True, "slot": "front-lead"}]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                physical.Composition.model_validate({**self.composition(), **change})
        for payload in ({"action": "save", "version": True, "composition": self.composition()},
                        {"action": "export", "version": 1, "replace": "true"}):
            model = physical.Save if payload["action"] == "save" else physical.Export
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                model.model_validate(payload)

    def test_selection_rejects_unoffered_images_or_unattributed_study(self):
        candidate = {"id": 1, "images": [{"url": "https://news.test/content/images/one.png"}]}
        sources = {"candidates": [candidate], "study_article_ids": [1]}
        article = {"id": 1, "slot": "front-lead", "headline": "Brief", "body": "37 cases", "source": "WHO",
                   "image_url": candidate["images"][0]["url"]}
        for change in ({"id": 99}, {"image_url": "https://other.test/image.png"},
                       {"image_url": "", "caption": "Credit"}, {"image_url": "", "image_alt": "Alt"},
                       {"caption": physical.ILLUSTRATION_LABEL}, {"headline": " "}, {"body": " "}, {"source": " "}):
            composition = physical.Composition.model_validate({**self.composition(), "articles": [{**article, **change}]}).model_dump()
            with self.subTest(change=change), self.assertRaises(HTTPException) as caught:
                physical.validate_selection(composition, sources, final=True)
            self.assertEqual(caught.exception.status_code, 422)
        composition = physical.Composition.model_validate({**self.composition(), "articles": [article],
            "knowledge": {"study": {"body": "Study result", "source": "WHO"}}}).model_dump()
        with self.assertRaisesRegex(HTTPException, "knowledge section"):
            physical.validate_selection(composition, sources, final=True)
        composition["articles"] = []
        composition["knowledge"]["study"]["source"] = ""
        with self.assertRaisesRegex(HTTPException, "source attribution"):
            physical.validate_selection(composition, sources, final=True)

    def test_final_selection_accepts_mixed_and_fully_imageless_articles(self):
        url = "https://news.test/content/images/one.png"
        sources = {"candidates": [{"id": 1, "images": [{"url": url}]}, {"id": 2, "images": []}],
                   "study_article_ids": []}
        composition = physical.Composition.model_validate({**self.composition(), "articles": [
            {"id": 1, "slot": "front-lead", "headline": "Lead", "body": "Saved brief", "source": "WHO", "image_url": url},
            {"id": 2, "slot": "back-main", "headline": "Back", "body": "Saved brief", "source": "WHO"}]}).model_dump()
        for image_url in (url, ""):
            with self.subTest(image_url=image_url):
                composition["articles"][0]["image_url"] = image_url
                before = deepcopy(composition)
                physical.validate_selection(composition, sources, final=True)
                self.assertEqual(composition, before)
                for field in ("headline", "body", "source"):
                    invalid = deepcopy(composition)
                    invalid["articles"][1][field] = " "
                    with self.assertRaisesRegex(HTTPException, "headline, brief and source"):
                        physical.validate_selection(invalid, sources, final=True)

    def test_optional_links_are_strict_and_do_not_change_main_or_other_knowledge_shapes(self):
        legacy = {**self.composition(), "highlights": [{"headline": "Old brief", "body": "Saved", "source": "WHO"}],
                  "knowledge": {"study": {"body": "Old study", "source": "WHO"}}}
        before = deepcopy(legacy)
        physical.validate_selection({**legacy, "articles": [], "surveillance": []}, {"candidates": []}, final=True)
        parsed = physical.Composition.model_validate(legacy).model_dump()
        for item in (parsed["highlights"][0], parsed["knowledge"]["study"]):
            self.assertIsNone(item["article_id"])
            self.assertEqual((item["image_url"], item["image_alt"], item["caption"]), ("", "", ""))
        self.assertEqual(legacy, before)
        self.assertNotIn("article_id", physical.Article(id=1, slot="front-lead").model_dump())
        for value in (True, 0, -1, "1", 1.0):
            for model in (physical.Highlight, physical.LinkedCopy):
                with self.subTest(model=model, value=value), self.assertRaises(ValueError):
                    model(article_id=value)
        with self.assertRaises(ValueError):
            physical.Article(id=1, slot="front-lead", article_id=1)
        for key in ("number", "medical", "seasonal", "history"):
            self.assertEqual(parsed["knowledge"][key], {"body": "", "source": ""})
            with self.assertRaises(ValueError):
                physical.Knowledge.model_validate({key: {"article_id": 1}})

    def test_linked_image_pairing_attribution_and_effective_custom_study_exclusivity(self):
        sources = {"candidates": [{"id": i, "images": [{"url": f"https://news.test/content/images/{i}.png"}]}
                                  for i in (792, 822)], "study_article_ids": [822]}
        study = {"article_id": 792, "body": "Custom saved study", "source": "WHO",
                 "image_url": sources["candidates"][0]["images"][0]["url"], "image_alt": "Saved alt", "caption": "Credit"}
        composition = physical.Composition.model_validate({**self.composition(), "knowledge": {"study": study},
            "articles": [{"id": 822, "slot": "front-lead", "headline": "Heat", "body": "Saved", "source": "WHO"}],
            "highlights": [{"article_id": 822, "headline": "Heat brief", "body": "Saved", "source": "WHO"}]}).model_dump()
        before = deepcopy(composition)
        physical.validate_selection(composition, sources, final=True)
        self.assertEqual(composition, before)
        for where in ("study", "brief"):
            for change in ({"article_id": 999}, {"article_id": None}, {"article_id": 822},
                           {"image_url": "", "image_alt": "Saved alt"},
                           {"image_url": "", "image_alt": "", "caption": "Credit"},
                           {"source": " "}, {"body": " "}, {"caption": physical.ILLUSTRATION_LABEL}):
                invalid = deepcopy(composition)
                if where == "study":
                    invalid["knowledge"]["study"].update(change)
                else:
                    invalid["highlights"] = [{"headline": "Brief", **study, **change}]
                    invalid["knowledge"]["study"] = {"body": "", "source": ""}
                with self.subTest(where=where, change=change), self.assertRaises(HTTPException):
                    physical.validate_selection(invalid, sources, final=True)
        for section in ("articles", "highlights"):
            invalid = deepcopy(composition)
            invalid[section][0]["id" if section == "articles" else "article_id"] = 792
            with self.subTest(section=section), self.assertRaisesRegex(HTTPException, "knowledge section"):
                physical.validate_selection(invalid, sources)
        legacy = deepcopy(composition)
        legacy["knowledge"]["study"] = {"body": "Legacy study", "source": "WHO"}
        with self.assertRaisesRegex(HTTPException, "knowledge section"):
            physical.validate_selection(legacy, sources)

    def test_editable_drafts_keep_all_surveillance_rows_and_only_limit_highlights(self):
        sources = {"candidates": [], "study_article_ids": []}
        draft = physical.Composition.model_validate({**self.composition(),
            "highlights": [{"headline": f"Highlight {i}", "body": f"Complete copy {i}"} for i in range(12)],
            "surveillance": [{"disease": f"Disease {i}", "place": f"Place {i}", "figure": f"{i} reports"} for i in range(14)]}).model_dump()
        self.assertEqual(len(draft["highlights"]), 12)
        self.assertEqual(len(draft["surveillance"]), 14)
        physical.validate_selection(draft, sources)
        for highlights, rows in ((6, 0), (12, 14)):
            composition = {**draft, "highlights": draft["highlights"][:highlights], "surveillance": draft["surveillance"][:rows]}
            with self.subTest(highlights=highlights, rows=rows), self.assertRaises(HTTPException) as caught:
                physical.validate_selection(composition, sources, final=True)
            self.assertEqual(caught.exception.status_code, 422)
            self.assertIn("five highlights", caught.exception.detail)
        physical.validate_selection({**draft, "highlights": draft["highlights"][:5]},
                                    sources, final=True)
        self.assertEqual(draft["surveillance_note"], "")
        self.assertEqual(draft["surveillance_format"], "legacy")
        for change in ({"surveillance_note": None}, {"surveillance_note": "x" * 100001},
                       {"opening": "x" * 20001},
                       {"surveillance_format": "unknown"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                physical.Composition.model_validate({**draft, **change})


class PhysicalPreparationTests(unittest.TestCase):
    def setUp(self):
        self.stories = [{"id": i, "headline": f"Snapshot headline {i}", "body": f"Snapshot body {i}",
                         "source_url": f"https://source.test/{i}", "source_title": "Saved source"}
                        for i in range(1, 10)]
        self.row = {"selection_inputs": {"stories": self.stories}, "week_start": date(2026, 10, 11),
                    "epi_system": "mmwr"}

    def prepare(self, section=None, native="<p>Saved opening</p>"):
        section = digest.article_section(self.stories) if section is None else section
        post = {"title": "Weekly", "html": native + section, "updated_at": "saved-revision"}
        before = deepcopy((self.row, post))
        db = MagicMock()
        db.execute.side_effect = lambda query, params: MagicMock(**{"fetchone.return_value": {"story_id": params[0]}})

        def article(client, publication):
            i = publication["story_id"]
            return {"id": f"{i:024x}", "title": f"Article headline {i}", "html": f"<p>Current article body {i}</p>",
                    "url": f"https://news.test/article-{i}/", "status": "published"}

        with patch.dict(os.environ, {"GHOST_PUBLIC_URL": "https://news.test", "GHOST_API_URL": "http://ghost:2368",
                                     "GHOST_ADMIN_API_KEY": KEY}), patch.object(physical, "lookup", side_effect=article):
            composition, sources, _ = physical.prepare_inputs(db, self.row, post)
        self.assertEqual((self.row, post), before)
        self.assertTrue(all(call.args[0].startswith("SELECT ") for call in db.execute.call_args_list))
        self.assertEqual(sources["weekly_html"], post["html"])
        self.assertEqual(composition["articles"], [], "Preparing candidates must not select main reports")
        return composition, sources

    def test_edited_reports_keep_weekly_copy_credit_and_nested_headings_without_limiting_candidates(self):
        section = digest.article_section(self.stories)
        section = section.replace('<h3><a href="https://source.test/1">Snapshot headline 1</a></h3><p>Snapshot body 1</p>',
            '<h3><span>Weekly edited headline</span></h3><figure><img src="photo.png">'
            '<figcaption>Image credit must not enter the body</figcaption></figure>'
            '<p>Weekly edited body with qualifications.</p><h4>Context</h4><p>Complete second paragraph.</p>'
            '<p><strong>المصدر:</strong> <a href="https://source.test/1">Weekly edited source</a></p>')
        section = section.replace('<p>Snapshot body 2</p>', '<p>Snapshot body 2</p>'
            '<p>المصدر: <a href="https://source.test/2">Dedicated source credit</a></p>')
        _, sources = self.prepare(section)
        candidates = sources["candidates"]
        self.assertEqual(len(candidates), 9, "The print limits must not truncate the offered digital membership")
        self.assertEqual((candidates[0]["headline"], candidates[0]["body"], candidates[0]["source"]),
            ("Weekly edited headline", "Weekly edited body with qualifications.\n\nContext\n\nComplete second paragraph.",
             "Weekly edited source"))
        self.assertEqual((candidates[1]["headline"], candidates[1]["body"], candidates[1]["source"]),
                         ("Snapshot headline 2", "Snapshot body 2", "Dedicated source credit"))
        self.assertEqual((candidates[2]["headline"], candidates[2]["body"]), ("Article headline 3", "Current article body 3"))

    def test_ambiguous_duplicate_and_inexact_report_sources_keep_current_article_fallback(self):
        section = (digest.SECTION_BEGIN + ''.join(f'<a href="{s["source_url"]}">member</a>' for s in self.stories)
            + '<h3>Ambiguous</h3><p>Do not substitute.</p><p>المصدر: '
              '<a href="https://source.test/1">One</a><a href="https://source.test/2">Two</a></p>'
              '<h3>Duplicate one</h3><p><a href="https://source.test/3">First copy</a></p>'
              '<h3>Duplicate two</h3><p><a href="https://source.test/3">Second copy</a></p>'
              '<h3>Inexact</h3><p><a href="https://source.test/4/">Different URL</a></p>' + digest.SECTION_END)
        _, sources = self.prepare(section)
        self.assertEqual([c["body"] for c in sources["candidates"]], [f"Current article body {i}" for i in range(1, 10)])
        self.stories[1]["source_url"] = self.stories[0]["source_url"]
        section = (digest.SECTION_BEGIN + '<h3>Shared URL</h3><p>Ambiguous saved membership.</p>'
                   '<p>المصدر: <a href="https://source.test/1">Shared</a></p>' + digest.SECTION_END)
        _, sources = self.prepare(section)
        self.assertEqual([c["body"] for c in sources["candidates"]], ["Current article body 1", "Current article body 2"])

    def test_sources_are_separate_for_briefs_and_all_knowledge_with_external_citations_and_aliases(self):
        native = ('<p>Saved opening</p><h2>أبرز أخبار الأسبوع</h2><ol>'
            '<li><strong>Linked brief</strong><p>Complete brief.</p><p>المصدر: '
            '<a href="https://source.test/1">Brief credit</a></p></li></ol>'
            '<h2>رقم يهمك</h2><p>Number copy.</p><p>المصدر: <a href="https://external.test/number">Number credit</a></p>'
            '<h2>دراسة على الماشي</h2><h3>Study context</h3><p>External study copy.</p>'
            '<p>المصدر: <a href="https://external.test/study">Study credit</a></p>'
            '<h2>معلومة طبية</h2><p>Medical copy.</p><p>المصدر: Medical credit</p>'
            '<h2>نصيحة موسمية</h2><p>Seasonal copy.</p><p>المصدر: Seasonal credit</p>'
            '<h2>في مثل هذا الاسبوع</h2><p>History copy.</p><p>المصدر: History credit</p>'
            '<h2>رصد الاسبوع</h2><table><tr><td>Disease</td><td>Place</td><td>37 reports</td></tr></table>')
        composition, sources = self.prepare(native=native)
        brief = composition["highlights"][0]
        self.assertEqual((brief["headline"], brief["body"], brief["source"], brief["article_id"]),
                         ("Linked brief", "Complete brief.", "Brief credit", 1))
        for key, body, source in (("number", "Number copy.", "Number credit"),
                ("study", "Study context\n\nExternal study copy.", "Study credit"),
                ("medical", "Medical copy.", "Medical credit"), ("seasonal", "Seasonal copy.", "Seasonal credit"),
                ("history", "History copy.", "History credit")):
            with self.subTest(key=key):
                self.assertEqual(composition["knowledge"][key]["body"], body)
                self.assertEqual(composition["knowledge"][key]["source"], source)
        self.assertIsNone(composition["knowledge"]["study"]["article_id"])
        self.assertEqual(sources["study_article_ids"], [])
        self.assertEqual(composition["surveillance"], [{"disease": "Disease", "place": "Place", "figure": "37 reports"}])
        self.assertEqual(composition["surveillance_format"], "legacy")

    def test_country_first_table_preserves_current_manual_copy_coverage_and_link_destinations(self):
        native = ('<p>Opening.</p><h2>رصد الأوبئة</h2><p>Coverage: weeks 41–44; reports through 2026-11-01.</p>'
            '<table><thead><tr><th>الدولة</th><th>المرض</th><th>العدد المجمع</th></tr></thead><tbody>'
            '<tr><td>Country</td><td><a href="https://source.test/1">Disease</a></td>'
            '<td>37 suspected cases<br>2 deaths<br>Actual report: 2026-10-31</td></tr></tbody></table>'
            '<p>Editor qualification. <a href="https://external.test/report?a=1&amp;b=2">Official report</a></p>')
        composition, _ = self.prepare(native=native)
        self.assertEqual(composition["surveillance_format"], "cumulative")
        self.assertEqual(composition["surveillance"], [{"place": "Country", "disease": "Disease",
            "figure": "37 suspected cases\n2 deaths\nActual report: 2026-10-31"}])
        self.assertEqual(composition["surveillance_note"],
            "Coverage: weeks 41–44; reports through 2026-11-01.\n\n"
            "Editor qualification. Official report (https://external.test/report?a=1&b=2)\n\nhttps://source.test/1")
        self.assertNotIn("37 suspected", composition["surveillance_note"])
        empty, _ = self.prepare(native='<p>Opening.</p><h2>رصد الأوبئة</h2><p>No verified counts available.</p>')
        self.assertEqual(empty["surveillance"], [])
        self.assertEqual(empty["surveillance_note"], "No verified counts available.")

    def test_lifetime_note_above_twenty_thousand_preserves_external_sources_not_local_fragments(self):
        note = "Saved report. " * 1500
        self.assertGreater(len(note), 20000)
        native = ('<p>Opening.</p><h2>رصد الأوبئة</h2>'
            '<table><thead><tr><th>الدولة</th><th>المرض</th><th>العدد المجمع</th></tr></thead>'
            '<tbody><tr><td>Country</td><td><a href="#surveillance-source-1">Disease</a></td>'
            '<td>37 cases</td></tr></tbody></table>'
            f'<p>{note}</p><p><a href="#surveillance-source-2">[2]</a> '
            '<a href="https://who.test/report#details">[1]</a></p>')
        composition, _ = self.prepare(native=native)
        self.assertEqual(composition["surveillance_note"],
                         note.strip() + "\n\n[2] [1] (https://who.test/report#details)")
        self.assertNotIn("#surveillance-source-", composition["surveillance_note"])
        self.assertEqual(composition["surveillance"][0]["disease"], "Disease")

    def test_legacy_generated_reports_inline_links_study_association_and_placeholders_remain_supported(self):
        native = ('<p>Saved opening</p><h2>أبرز أخبار الأسبوع</h2><ol>'
            '<li><strong><a href="https://source.test/1">Legacy brief</a></strong><br>Legacy body.</li>'
            '<li><strong><a href="https://source.test/2">Study duplicate</a></strong><br>Not a brief.</li></ol>'
            '<h2>دراسة الأسبوع مبسّطة</h2><p>Legacy study <a href="https://source.test/2">Source</a></p>'
            '<h2>معلومة طبية</h2><p>✍️ للمحرر: instruction only</p>')
        composition, sources = self.prepare(native=native)
        self.assertEqual([c["body"] for c in sources["candidates"]], [f"Current article body {i}" for i in range(1, 10)])
        self.assertEqual(len(composition["highlights"]), 1)
        brief = composition["highlights"][0]
        self.assertEqual((brief["body"], brief["source"], brief["article_id"]), ("Legacy body.", "Saved source", 1))
        study = composition["knowledge"]["study"]
        self.assertEqual((study["body"], study["source"], study["article_id"]), ("Legacy study Source", "Saved source", 2))
        self.assertEqual(composition["knowledge"]["medical"], {"body": "", "source": ""})
        self.assertEqual(sources["study_article_ids"], [2])

    def test_external_inline_knowledge_citations_survive_without_saved_candidate_associations(self):
        native = ('<p>Saved opening</p><h2>دراسة الأسبوع مبسّطة</h2>'
            '<p>External study <a href="https://external.test/study">Reference</a></p>'
            '<h2>معلومة طبية</h2><p>Medical copy.</p><p>المصدر: '
            '<a href="https://source.test/1">Saved source</a> and '
            '<a href="https://external.test/medical">External credit</a></p>'
            '<h2>رقم الأسبوع</h2><p>Number <a href="https://source.test/1">Source</a> '
            '<a href="https://external.test/number">Reference</a></p>')
        composition, _ = self.prepare(native=native)
        study = composition["knowledge"]["study"]
        self.assertEqual((study["body"], study["source"], study["article_id"]),
                         ("External study Reference", "https://external.test/study", None))
        self.assertEqual(composition["knowledge"]["medical"],
                         {"body": "Medical copy.", "source": "Saved source and External credit"})
        self.assertEqual(composition["knowledge"]["number"]["source"], "Saved source، https://external.test/number")

    def test_curated_digital_sections_use_existing_print_parser_and_keep_editor_changes(self):
        sections = {kind: {"id": kind, "body": "Curated copy " + kind, "source_title": "Curated source",
                           "source_url": "https://external.test/" + kind}
                    for kind in ("medical", "seasonal", "history")}
        issued = date(2026, 10, 11)
        _, markup = digest.render_digest(self.stories, digest.DigestInput(intro="Opening", top_story_ids=[1]),
                                         issued, digest.reporting_week(issued), knowledge=sections)
        markup = markup.replace("Curated copy medical", "Human edited medical copy")
        composition, _ = self.prepare(section="", native=markup)
        for kind, item in sections.items():
            self.assertEqual(composition["knowledge"][kind]["body"],
                             "Human edited medical copy" if kind == "medical" else item["body"])
            self.assertEqual(composition["knowledge"][kind]["source"], item["source_title"])


class PhysicalTransportTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"LLM_BASE_URL": "https://model.test/v1/", "LLM_API_KEY": "boundary-secret",
            "LLM_MODEL": "suggestion-fixture", "APP_TOKEN": "renderer-secret", "PHYSICAL_RENDERER_URL": "http://renderer.test/"})
        env.start()
        self.addCleanup(env.stop)
        dictionaries = deepcopy(physical.load_dictionaries())
        dictionaries["medical"]["terms"]["WHO"] = "Frozen WHO name"
        self.saved = {"composition": {"opening": "Preliminary WHO reports 37 cases; reporting remains incomplete."},
            "sources": {"candidates": [{"id": 7, "headline": "WHO preliminary study", "body":
                "Preliminary WHO study reports 37 cases; causality is not established."},
                {"id": 8, "headline": "Another article", "body": "999 cases in another study."}]},
            "dictionaries": dictionaries}

    def transport(self, respond):
        return patch.object(physical.httpx, "Client", side_effect=lambda **kwargs:
            REAL_CLIENT(transport=httpx.MockTransport(respond), **kwargs))

    def test_optional_article_and_opening_suggestions_use_only_saved_copy_and_frozen_dictionaries(self):
        before = deepcopy(self.saved)
        with patch.dict(os.environ, {"LLM_API_KEY": ""}), patch.object(physical.httpx, "Client") as client:
            with self.assertRaises(HTTPException) as caught:
                physical.suggest_copy(self.saved, 7)
            self.assertEqual(caught.exception.status_code, 422)
            self.assertIn("enter print copy manually", caught.exception.detail)
            client.assert_not_called()
        supplied = []
        def respond(request):
            self.assertEqual(request.method, "POST")
            self.assertEqual(str(request.url), "https://model.test/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer boundary-secret")
            payload = json.loads(request.content)
            self.assertEqual(payload["model"], "suggestion-fixture")
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            self.assertIn("Preserve uncertainty, essential qualifications and all values", payload["messages"][0]["content"])
            context = json.loads(payload["messages"][1]["content"])
            supplied.append(context)
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(context["saved"])}}]})
        with self.transport(respond), patch.object(physical, "load_dictionaries", side_effect=AssertionError("Use frozen dictionaries")):
            article = physical.suggest_copy(self.saved, 7)
            opening = physical.suggest_copy(self.saved, 0)
        self.assertEqual(article, {"id": 7, "headline": "Frozen WHO name preliminary study",
            "body": "Preliminary Frozen WHO name study reports 37 cases; causality is not established."})
        self.assertEqual(opening, {"opening": "Preliminary Frozen WHO name reports 37 cases; reporting remains incomplete."})
        candidate = self.saved["sources"]["candidates"][0]
        self.assertEqual(supplied, [{"saved": {"headline": candidate["headline"], "body": candidate["body"]},
            "dictionaries": self.saved["dictionaries"]}, {"saved": self.saved["composition"], "dictionaries": self.saved["dictionaries"]}])
        self.assertEqual(self.saved, before, "Suggestions must not save or approve copy automatically")

    def test_suggestions_reject_unknown_ids_bad_fields_figures_characters_and_provider_failures(self):
        before = deepcopy(self.saved)
        with patch.object(physical.httpx, "Client") as client, self.assertRaises(HTTPException) as caught:
            physical.suggest_copy(self.saved, 99)
        self.assertEqual(caught.exception.status_code, 422)
        client.assert_not_called()
        valid = {"headline": "WHO preliminary study", "body": "Preliminary results: 37 cases; causality is not established."}
        invalid = [(7, {**valid, "extra": "unrequested"}), (7, {"headline": valid["headline"]}),
            (7, {**valid, "body": "999 cases"}), (7, {**valid, "body": "38 cases"}),
            (7, {**valid, "body": ""}), (7, {**valid, "body": 37}),
            (7, {**valid, "headline": "x" * 201}), (7, {**valid, "body": "x" * 1201}),
            (0, {"opening": "38 cases"}), (0, {"opening": "x" * 451}),
            (0, {"opening": "37 cases", "body": "unrequested"}),
            *[(7, {**valid, field: "invalid" + char}) for field in ("headline", "body") for char in ("\x00", "\x7f", "\ud800")],
            *[(0, {"opening": "invalid" + char}) for char in ("\x00", "\x7f", "\ud800")]]
        for article_id, result in invalid:
            response = httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(result)}}]})
            with self.subTest(article_id=article_id, result=result), self.transport(lambda request: response):
                with self.assertRaises(HTTPException) as caught:
                    physical.suggest_copy(self.saved, article_id)
                self.assertEqual(caught.exception.status_code, 422)
                self.assertLessEqual(len(caught.exception.detail), 200)
                self.assertEqual(self.saved, before)
        for response in (httpx.Response(429, text="boundary-secret" * 1000), httpx.Response(500, text="boundary-secret"),
                         httpx.Response(200, content=b"not JSON: boundary-secret"), httpx.Response(200, json={"choices": []}),
                         httpx.Response(200, json={"choices": [{"message": {"content": "not JSON: boundary-secret"}}]}),
                         httpx.ReadTimeout("boundary-secret" * 1000)):
            def respond(request):
                if isinstance(response, Exception):
                    raise response
                return response
            with self.subTest(response=response), self.transport(respond):
                with self.assertRaises(HTTPException) as caught:
                    physical.suggest_copy(self.saved, 7)
                self.assertEqual(caught.exception.status_code, 422)
                self.assertLessEqual(len(caught.exception.detail), 200)
                self.assertNotIn("boundary-secret", caught.exception.detail)
                self.assertIn("no-store", caught.exception.headers["Cache-Control"])
        self.assertEqual(self.saved, before)

    def test_renderer_posts_authenticated_html_and_pdf_payloads_and_requires_auth(self):
        with patch.dict(os.environ, {"APP_TOKEN": ""}), patch.object(physical.httpx, "Client") as client:
            with self.assertRaises(HTTPException) as caught:
                physical.renderer("/html", {"composition": {}})
            self.assertEqual(caught.exception.status_code, 503)
            client.assert_not_called()
        requests = []
        prepared = {"html": "<!doctype html><p>Frozen copy</p>", "template_version": physical.TEMPLATE_VERSION}
        pdf = b"%PDF-1.7\nsynthetic two-sided output"
        def respond(request):
            requests.append(request)
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.host, "renderer.test")
            self.assertEqual(request.headers["Authorization"], "Bearer renderer-secret")
            return (httpx.Response(200, json=prepared) if request.url.path == "/html" else
                    httpx.Response(200, content=pdf, headers={"X-Print-Checks": json.dumps(CHECKS)}))
        payload = {"composition": deepcopy(self.saved["composition"]), "images": {}}
        with self.transport(respond):
            self.assertEqual(physical.renderer("/html", payload), prepared)
            self.assertEqual(physical.renderer("/render", {"html": prepared["html"]}), (pdf, CHECKS))
        self.assertEqual([request.url.path for request in requests], ["/html", "/render"])
        self.assertEqual([json.loads(request.content) for request in requests], [payload, {"html": prepared["html"]}])

    def test_frozen_preview_downloads_only_selected_images_and_keeps_real_image_errors(self):
        url = "https://news.test/content/images/one.png"
        composition = physical.Composition(title="Weekly", year=2026, week=41, date_label="October", opening="Opening",
            articles=[physical.Article(id=i, slot=slot, headline="Headline", body="Brief", source="WHO")
                      for i, slot in ((1, "front-lead"), (2, "back-main"), (3, "back-support"))]).model_dump()
        saved = {"composition": composition, "sources": {"study_article_ids": [],
            "candidates": [{"id": i, "images": [{"url": url}]} for i in (1, 2, 3)]}}
        requests = []
        def respond(request):
            requests.append(request)
            self.assertEqual(str(request.url), "http://ghost:2368/content/images/one.png")
            return httpx.Response(200, content=PNG)
        with patch.dict(os.environ, {"GHOST_API_URL": "http://ghost:2368", "GHOST_ADMIN_API_KEY": KEY,
                                    "GHOST_PUBLIC_URL": "https://news.test"}), \
             patch.object(physical, "renderer", return_value={"html": "frozen"}) as render, self.transport(respond):
            before = deepcopy(saved)
            physical.frozen_preview(saved)
            self.assertEqual(requests, [])
            render.assert_called_with("/html", {"composition": composition, "images": {}})
            self.assertEqual(saved, before)
            for article in composition["articles"][1:]:
                article.update(image_url=url, image_alt="Saved alt", caption="Saved credit")
            physical.frozen_preview(saved)
            self.assertEqual(len(requests), 1, "Shared selected bytes are loaded once; the imageless lead is skipped")
            render.assert_called_with("/html", {"composition": composition,
                "images": {url: "data:image/png;base64," + base64.b64encode(PNG).decode()}})
            for response, error in ((httpx.Response(404), HTTPException), (httpx.Response(200, content=b"corrupt"), ServiceError)):
                with self.subTest(status=response.status_code), self.transport(lambda request: response):
                    render.reset_mock()
                    with self.assertRaises(error):
                        physical.frozen_preview(saved)
                    render.assert_not_called()
            composition["articles"][1]["image_url"] = "https://external.test/photo.png"
            with self.assertRaisesRegex(HTTPException, "offered"):
                physical.frozen_preview(saved)
            saved["sources"]["candidates"][1]["images"].append({"url": "https://external.test/photo.png"})
            with self.assertRaisesRegex(ServiceError, "invalid image URL"):
                physical.frozen_preview(saved)

    def test_prepare_links_only_unique_exact_sources_and_preserves_copy_and_image_metadata(self):
        url = "https://news.test/content/images/one.png"
        stories = [{"id": i, "source_url": f"https://source.test/{i}", "source_title": "Saved source"} for i in (1, 2)]
        section = '<section>' + ''.join(f'<a href="{s["source_url"]}">member</a>' for s in stories) + '</section>'
        post = {"title": "Weekly", "html": '<p>Saved opening</p><h2>أبرز أخبار الأسبوع</h2><ol>'
            '<li><strong>Unique brief</strong>Saved qualification <a href="https://source.test/1">Source</a></li>'
            '<li><strong>Unlinked brief</strong>Saved text <a href="https://source.test/1/">Source</a></li>'
            '</ol><h2>دراسة الأسبوع مبسّطة</h2><p>Saved study <a href="https://source.test/2">Source</a></p>' + section}
        db = MagicMock()
        def article(client, publication):
            return {"id": "a" * 24, "title": "Saved title", "html": "<p>Saved body</p>", "status": "published",
                    "url": "https://news.test/saved-article/",
                    "feature_image": url, "feature_image_alt": "WHO saved alt 1000",
                    "feature_image_caption": "<b>Saved credit</b>"}
        with patch.dict(os.environ, {"GHOST_PUBLIC_URL": "https://news.test", "GHOST_API_URL": "http://ghost:2368",
                                     "GHOST_ADMIN_API_KEY": KEY}), \
             patch.object(physical.digest, "managed_section", return_value=section), \
             patch.object(physical, "lookup", side_effect=article):
            composition, sources, _ = physical.prepare_inputs(db,
                {"selection_inputs": {"stories": stories}, "week_start": date(2026, 10, 11), "epi_system": "mmwr"}, post)
            brief, unlinked = composition["highlights"]
            study = composition["knowledge"]["study"]
            self.assertEqual((brief["article_id"], study["article_id"]), (1, 2))
            self.assertEqual(brief["body"], "Saved qualification Source")
            self.assertEqual(study["body"], "Saved study Source")
            for item in (brief, study):
                self.assertEqual((item["image_url"], item["image_alt"], item["caption"]),
                                 (url, "WHO saved alt 1000", "Saved credit"))
                self.assertEqual(item["source"], "Saved source")
            self.assertIsNone(unlinked["article_id"])
            self.assertEqual(unlinked["image_url"], "")
            self.assertEqual(sources["study_article_ids"], [2])
            self.assertEqual(sources["weekly_html"], post["html"])
            candidates = sources["candidates"]
            self.assertEqual(physical.source_association('<a href="https://source.test/1">one</a>',
                             [candidates[0], {**candidates[0], "id": 3}]), {})
            self.assertEqual(physical.source_association(section, candidates), {})
            candidates[0]["images"] = [{"url": "https://outside.test/photo.png"},
                {"url": url, "alt": "Saved alt", "caption": physical.ILLUSTRATION_LABEL}]
            self.assertEqual(physical.source_association('<a href="https://source.test/1">one</a>', candidates),
                {"article_id": 1, "image_url": url, "image_alt": "Saved alt", "caption": ""})
            candidates[0]["images"] = []
            self.assertEqual(physical.source_association('<a href="https://source.test/1">one</a>', candidates), {"article_id": 1})

    def test_state_reads_legacy_text_only_blocks_without_association_or_backfill(self):
        composition = {"highlights": [{"headline": "Saved brief", "body": "Saved", "source": "WHO"}],
                       "knowledge": {"study": {"body": "Saved custom study", "source": "WHO"}}}
        saved = {"composition": composition, "version": 5, "approved_at": None,
                 "sources": {"candidates": [{"id": 792, "images": [{"url": "saved-url"}]}], "study_article_ids": [822]}}
        current = {"current_version": 5, "status": "idle", "error": None, "artifact_version": None}
        before = deepcopy(saved)
        db = MagicMock()
        with patch.object(physical, "edition", return_value=current), \
             patch.object(physical, "version_row", return_value=saved), \
             patch.object(physical, "source_association", side_effect=AssertionError("No read-time association")):
            result = physical.state(db, {"id": 7}, {"status": "draft"})
        self.assertEqual(result["composition"], composition)
        self.assertEqual(result["candidates"], saved["sources"]["candidates"])
        self.assertEqual(result["study_article_ids"], [822])
        self.assertEqual(saved, before)
        db.execute.assert_not_called()

    def test_frozen_preview_collects_three_articles_five_briefs_and_study_once_per_selected_url(self):
        urls = [f"https://news.test/content/images/{i}.png" for i in range(3)]
        sources = {"study_article_ids": [9], "candidates": [
            {"id": i, "images": [{"url": url} for url in urls]} for i in range(1, 10)]}
        composition = physical.Composition(title="Weekly", year=2026, week=41, date_label="October", opening="Opening",
            articles=[physical.Article(id=i, slot=slot, headline="Headline", body="Brief", source="WHO", image_url=urls[0])
                      for i, slot in ((1, "front-lead"), (2, "back-main"), (3, "back-support"))],
            highlights=[physical.Highlight(article_id=i, headline="Brief", body="Saved", source="WHO", image_url=urls[1])
                        for i in range(4, 9)],
            knowledge=physical.Knowledge(study=physical.LinkedCopy(article_id=9, body="Study", source="WHO", image_url=urls[1]))).model_dump()
        composition["articles"][1]["image_url"] = ""
        composition["highlights"][1]["image_url"] = ""
        saved = {"composition": composition, "sources": sources}
        before = deepcopy(saved)
        requests = []
        def respond(request):
            requests.append(request.url.path)
            return httpx.Response(200, content=PNG)
        with patch.dict(os.environ, {"GHOST_PUBLIC_URL": "https://news.test", "GHOST_API_URL": "http://ghost:2368",
                                     "GHOST_ADMIN_API_KEY": KEY}), \
             patch.object(physical, "renderer", return_value={"html": "frozen"}) as render, self.transport(respond):
            physical.frozen_preview(saved)
        self.assertEqual(requests, ["/content/images/0.png", "/content/images/1.png"])
        self.assertEqual(set(render.call_args.args[1]["images"]), set(urls[:2]))
        self.assertEqual(saved, before)

    def test_preview_omits_only_duplicate_source_captions_without_changing_saved_copy(self):
        url = "https://news.test/content/images/source.png"
        composition = physical.Composition(title="Weekly", year=2026, week=43, date_label="October", opening="Opening",
            articles=[physical.Article(id=1, slot="front-lead", headline="Headline", body="Report", source="WHO", image_url=url)],
            highlights=[physical.Highlight(article_id=2, headline="Brief", body="Brief", source="WHO", image_url=url)],
            knowledge=physical.Knowledge(study=physical.LinkedCopy(article_id=3, body="Study", source="WHO", image_url=url))).model_dump()
        saved = {"composition": composition, "sources": {"study_article_ids": [3], "candidates": [
            {"id": i, "images": [{"url": url}]} for i in (1, 2, 3)]}, "dictionaries": physical.load_dictionaries()}
        items = [composition["articles"][0], composition["highlights"][0], composition["knowledge"]["study"]]
        for caption, source, duplicate in (
                ("المصدر: WHO", "WHO", True),
                ("المصدر ：  WHO\n", "منظمة الصحة العالمية", True),
                ("المصدر: As the season nears, RSV guidance", "As the season nears, الفيروس المخلوي التنفسي guidance", True),
                ("المصدر: Photograph by a different agency", "WHO", False),
                ("المصدر: WHO\nPhoto: Photographer", "WHO", False),
                ("Photograph of a clinic", "WHO", False)):
            with self.subTest(caption=caption):
                for item in items:
                    item.update(caption=caption, source=source)
                before = deepcopy(saved)
                with patch.dict(os.environ, {"GHOST_PUBLIC_URL": "https://news.test", "GHOST_API_URL": "http://ghost:2368",
                                             "GHOST_ADMIN_API_KEY": KEY}), \
                     patch.object(physical, "renderer", return_value={"html": "frozen"}) as render, \
                     self.transport(lambda request: httpx.Response(200, content=PNG)):
                    physical.frozen_preview(saved)
                rendered = render.call_args.args[1]["composition"]
                for item in [rendered["articles"][0], rendered["highlights"][0], rendered["knowledge"]["study"]]:
                    self.assertEqual(item["caption"], "" if duplicate else caption)
                    self.assertEqual(item["source"], source)
                self.assertEqual(saved, before)

    def test_old_frozen_preview_and_export_retry_never_recompose_or_fetch(self):
        db = MagicMock()
        db.__enter__.return_value = db
        html = '<html data-template-version="classic-newspaper-v1">Saved old copy</html>'
        saved = {"version": 1, "approved_at": "saved", "frozen_html": html,
                 "template_version": "classic-newspaper-v1", "html_sha256": sha256(html.encode()).hexdigest()}
        current = {"current_version": 1, "digest_id": 7, "requested_version": 1}
        with patch.object(physical, "connect", return_value=db), \
             patch.object(physical, "issue", return_value={"id": 7}), \
             patch.object(physical, "ghost_post", return_value={"status": "published"}), \
             patch.object(physical, "edition", return_value=current), \
             patch.object(physical, "version_row", return_value=saved), \
             patch.object(physical, "frozen_preview", side_effect=AssertionError("Keep frozen HTML")), \
             patch.object(physical.httpx, "Client", side_effect=AssertionError("No image fetch")), \
             patch.object(physical, "renderer", return_value=(b"%PDF-old", CHECKS)) as render:
            response = physical.preview("a" * 24, physical.Preview(version=1))
            self.assertEqual(response.body, b"%PDF-old")
            render.assert_called_once_with("/render", {"html": html, "preview": True})
            def execute(query, params=None):
                result = MagicMock()
                result.fetchone.return_value = (saved if "SELECT * FROM newsletter_print_versions" in query else
                    current if "SELECT e.*" in query else {"id": 7, "locked": True, "digest_id": 7})
                return result
            db.execute.side_effect = execute
            render.reset_mock()
            render.side_effect = [HTTPException(503, "Temporary failure"), (b"%PDF-old", CHECKS)]
            self.assertTrue(physical.process_export())
            self.assertTrue(physical.process_export())
            self.assertEqual(render.call_args_list, [unittest.mock.call("/render", {"html": html})] * 2)
            self.assertTrue(any("attempts=attempts+1" in call.args[0] for call in db.execute.call_args_list))

    def test_renderer_bounds_diagnostics_and_rejects_invalid_content_or_upstream_errors(self):
        for error, expected in (("Both sides overflow", "Both sides overflow"),
                                ("x" * 500, "x" * 500), ("x" * 501, "Print validation failed"),
                                (42, "Print validation failed"), ("x" * 5000, "Print resource exceeds the allowed size")):
            with self.subTest(error_length=len(str(error))), self.transport(lambda request: httpx.Response(422, json={"error": error})):
                with self.assertRaises(HTTPException) as caught:
                    physical.renderer("/render", {"html": "Frozen copy"})
                self.assertEqual(caught.exception.status_code, 422)
                self.assertEqual(caught.exception.detail, expected)
                self.assertLessEqual(len(caught.exception.detail), 500)
                self.assertIn("no-store", caught.exception.headers["Cache-Control"])
        invalid = [("/html", httpx.Response(200, json={"html": "copy", "template_version": "wrong-version"})),
            ("/html", httpx.Response(200, json={"html": "old", "template_version": "classic-newspaper-v1"})),
            ("/html", httpx.Response(200, json={"html": 37, "template_version": physical.TEMPLATE_VERSION})),
            ("/html", httpx.Response(200, json=[])), ("/html", httpx.Response(200, content=b"not JSON: renderer-secret")),
            ("/render", httpx.Response(200, content=b"not PDF", headers={"X-Print-Checks": json.dumps(CHECKS)})),
            ("/render", httpx.Response(200, content=b"%PDF-1.7\n", headers={"X-Print-Checks": "{}"})),
            ("/render", httpx.Response(200, content=b"%PDF-1.7\n")),
            ("/render", httpx.Response(200, content=b"%PDF-1.7\n", headers={"X-Print-Checks": "invalid JSON"})),
            ("/render", httpx.Response(422, content=b"not JSON: renderer-secret")),
            ("/render", httpx.Response(422, json=[])),
            ("/render", httpx.Response(503, text="renderer-secret" * 1000)),
            ("/render", httpx.Response(302, headers={"Location": "https://other.test/"})),
            ("/render", httpx.ReadTimeout("renderer-secret" * 1000))]
        for path, response in invalid:
            requests = []
            def respond(request):
                requests.append(request)
                if isinstance(response, Exception):
                    raise response
                return response
            with self.subTest(path=path, response=response), self.transport(respond):
                with self.assertRaises(HTTPException) as caught:
                    physical.renderer(path, {"html": "Frozen copy"})
                self.assertEqual(caught.exception.status_code, 503)
                self.assertLessEqual(len(caught.exception.detail), 200)
                self.assertNotIn("renderer-secret", caught.exception.detail)
                self.assertIn("no-store", caught.exception.headers["Cache-Control"])
                self.assertEqual(len(requests), 1, "Upstream redirects must not be followed")

    def test_overflow_pdf_is_preview_only_and_checks_are_explicit_and_bounded(self):
        checks = {"pages": 2, "fits": False, "layout_errors": ["Text/image overflow; shorten or rearrange explicitly"]}
        def response(value):
            return httpx.Response(200, content=b"%PDF-preview", headers={"X-Print-Checks": json.dumps(value)})
        with self.transport(lambda request: response(checks)):
            self.assertEqual(physical.renderer("/render", {"html": "saved", "preview": True}), (b"%PDF-preview", checks))
            with self.assertRaises(HTTPException) as caught:
                physical.renderer("/render", {"html": "saved"})
            self.assertEqual(caught.exception.status_code, 422)
        for invalid in ({"pages": 2}, {**checks, "fits": "false"}, {**checks, "fits": True},
                        {**checks, "layout_errors": "overflow"}, {**checks, "layout_errors": [None]},
                        {**checks, "layout_errors": ["bad\r\nheader"]}, {**checks, "layout_errors": ["x" * 4096]}):
            with self.subTest(checks=invalid), self.transport(lambda request: response(invalid)):
                with self.assertRaises(HTTPException) as caught:
                    physical.renderer("/render", {"html": "saved", "preview": True})
                self.assertEqual(caught.exception.status_code, 503)

    def test_diagnostic_preview_returns_pdf_without_freezing_and_checks_current_version(self):
        db = MagicMock()
        db.__enter__.return_value = db
        current = {"current_version": 1}
        saved = {"frozen_html": None}
        prepared = {"html": "saved HTML", "template_version": physical.TEMPLATE_VERSION}
        checks = {"fits": False, "layout_errors": ["overflow " * 100]}
        with patch.object(physical, "connect", return_value=db), \
             patch.object(physical, "issue", return_value={"id": 7}), \
             patch.object(physical, "ghost_post"), \
             patch.object(physical, "edition", return_value=current) as edition, \
             patch.object(physical, "version_row", return_value=saved), \
             patch.object(physical, "frozen_preview", return_value=prepared), \
             patch.object(physical, "renderer", return_value=(b"%PDF-preview", checks)) as render:
            response = physical.preview("a" * 24, physical.Preview(version=1))
            self.assertEqual(response.body, b"%PDF-preview")
            self.assertEqual(response.headers["X-EpiNews-Print-Fits"], "false")
            self.assertEqual(len(response.headers["X-EpiNews-Print-Warning"]), 500)
            self.assertIn("no-store", response.headers["Cache-Control"])
            render.assert_called_once_with("/render", {"html": "saved HTML", "preview": True})
            self.assertFalse(any("UPDATE" in call.args[0] for call in db.execute.call_args_list))
            with self.assertRaises(HTTPException) as caught:
                physical.change("a" * 24, physical.Approve(action="approve", version=1))
            self.assertEqual(caught.exception.status_code, 422)
            self.assertFalse(any("UPDATE" in call.args[0] for call in db.execute.call_args_list))
            edition.side_effect = [current, {"current_version": 2}]
            with self.assertRaises(HTTPException) as caught:
                physical.preview("a" * 24, physical.Preview(version=1))
            self.assertEqual(caught.exception.status_code, 409)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required for PostgreSQL integration")
class PhysicalSQLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "newsletter_physical_" + uuid4().hex
        cls.env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PGOPTIONS": f"-c search_path={cls.schema}",
            "GHOST_API_URL": "http://ghost:2368", "GHOST_PUBLIC_URL": "https://news.test", "GHOST_ADMIN_API_KEY": KEY,
            "APP_TOKEN": "physical-test-only", "EPINEWS_REQUIRE_AUTH": "true", "GHOST_PUBLISHING_ENABLED": "false",
            "ASSESSMENT_ENABLED": "false", "TYPESAFE_ENABLED": "false", "NEWSLETTER_EPI_WEEK": "mmwr",
        })
        cls.env.start()
        cls.addClassCleanup(cls.env.stop)
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
        cls.addClassCleanup(cls.drop_schema)
        initialize()

    @classmethod
    def drop_schema(cls):
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))

    def setUp(self):
        with connect() as db:
            db.execute("TRUNCATE newsletter_sources,newsletter_columns,newsletter_state,newsletter_digests RESTART IDENTITY CASCADE")
        initialize()
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.staff = {"Authorization": "Bearer physical-test-only"}
        self.posts = {}
        self.main = self.story("Main edited headline")
        self.study = self.story("Study edited headline")
        self.removed = self.story("Removed from the current weekly")
        self.unrelated = self.story("Not a member of this weekly")
        members = [self.main, self.study, self.removed]
        self.weekly = {"id": uuid4().hex[:24], "type": "post", "status": "draft", "visibility": "public",
            "title": "Current Ghost weekly title", "updated_at": "2026-10-18T12:00:00.000Z",
            "html": "<p>Current editorial opening with 37 cases.</p><h2>أبرز أخبار الأسبوع</h2>"
                f'<ol><li><strong><a href="{self.main["source_url"]}">Edited highlight</a></strong><br>37 cases.</li></ol>'
                '<h2>دراسة الأسبوع مبسّطة</h2>'
                f'<p><a href="{self.study["source_url"]}">Edited study qualification.</a></p>'
                + digest.article_section([self.main, self.study])
                + '<h2>معلومة طبية</h2><p>✍️ للمحرر: editor instruction, not a fact</p>'}
        with connect() as db:
            self.digest = db.execute("""INSERT INTO newsletter_digests(week_start,integration_id,status,ghost_id,
                title,html,story_count,selection_inputs,epi_system,revision) VALUES (%s,%s,'delivered',%s,
                'Saved digital title','Saved digital HTML',3,%s,'mmwr',4) RETURNING *""",
                (date(2026, 10, 11), uuid4(), self.weekly["id"], Jsonb({"stories": members}))).fetchone()
        self.path = f'/api/ghost/posts/{self.weekly["id"]}/print'
        self.public = f'/api/public/weekly/{self.weekly["id"]}/print'
        self.render_calls = []
        self.image_requests = []
        self.render_hook = None
        self.render_error = None
        self.render_checks = deepcopy(CHECKS)
        self.ghost_error = None
        self.image_status = 200
        self.image_bytes = PNG
        self.ghost_reads = []
        for target, kwargs in (("newsletter.app.observe", {"return_value": "written"}),
                               ("newsletter.physical.lookup", {"side_effect": self.lookup}),
                               ("newsletter.physical.renderer", {"side_effect": self.render}),
                               ("newsletter.physical.httpx.Client", {"side_effect": lambda **kw: REAL_CLIENT(
                                   transport=httpx.MockTransport(self.image_response), **kw)})):
            mocked = patch(target, **kwargs)
            mocked.start()
            self.addCleanup(mocked.stop)
        self.digital_before = self.digital_rows()

    def tearDown(self):
        # Print actions must never rewrite source/job/article or digital-delivery history.
        self.assertEqual(self.digital_rows(), self.digital_before)

    def story(self, headline):
        with connect() as db:
            source = db.execute("SELECT id FROM newsletter_sources LIMIT 1").fetchone()
            if source is None:
                source = db.execute("INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'WHO','https://who.test/feed') RETURNING id",
                                    (uuid4(),)).fetchone()
            job = db.execute("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,raw_content,status)
                VALUES (%s,%s,'WHO',%s,'Saved source content','complete') RETURNING id""",
                (source["id"], uuid4().hex, "https://who.test/" + uuid4().hex)).fetchone()["id"]
            column = db.execute("SELECT min(id) AS id FROM newsletter_columns").fetchone()["id"]
            story = db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body)
                VALUES (%s,%s,%s,'Saved original snapshot') RETURNING id""", (job, column, headline)).fetchone()["id"]
            ghost_id = uuid4().hex[:24]
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,status,ghost_status,ghost_id,
                delivered_at,published_revision) VALUES (%s,%s,'published','published',%s,now(),1)""", (story, uuid4(), ghost_id))
            source_url = db.execute("SELECT source_url FROM newsletter_jobs WHERE id=%s", (job,)).fetchone()["source_url"]
        self.posts[ghost_id] = {"id": ghost_id, "type": "post", "status": "published", "visibility": "public",
            "title": headline, "html": "<p>Current complete edited article, 37 cases and qualifications.</p>",
            "url": f"https://news.test/story-{story}/", "feature_image": f"https://news.test/content/images/{story}.png",
            "feature_image_alt": "Current alt", "feature_image_caption": "<b>WHO</b> &amp; team"}
        return {"id": story, "headline": headline, "body": "Saved digital article body", "source_title": "WHO",
                "source_url": source_url, "ghost_id": ghost_id, "publication_url": f"https://news.test/story-{story}/"}

    def digital_rows(self):
        with connect() as db:
            return {name: db.execute(sql.SQL("SELECT * FROM {} ORDER BY 1").format(sql.Identifier(name))).fetchall()
                    for name in ("newsletter_sources", "newsletter_jobs", "newsletter_stories", "newsletter_publications", "newsletter_digests")}

    def lookup(self, client, row):
        self.ghost_reads.append(row["ghost_id"])
        if self.ghost_error:
            raise self.ghost_error
        return deepcopy(self.weekly if row["ghost_id"] == self.digest["ghost_id"] else self.posts.get(row["ghost_id"]))

    def image_response(self, request):
        self.image_requests.append(request)
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.url.host, "ghost")
        self.assertTrue(request.url.path.startswith("/content/images/"))
        self.assertEqual(request.headers["Host"], "news.test")
        self.assertEqual(request.headers["X-Forwarded-Proto"], "https")
        return httpx.Response(self.image_status, content=self.image_bytes)

    def render(self, path, payload):
        self.render_calls.append((path, deepcopy(payload)))
        if path == "/html":
            return {"html": "<!doctype html>" + json.dumps(payload, sort_keys=True, ensure_ascii=False),
                    "template_version": physical.TEMPLATE_VERSION}
        self.assertEqual(path, "/render")
        if self.render_hook:
            hook, self.render_hook = self.render_hook, None
            hook()
        if self.render_error:
            raise self.render_error
        return b"%PDF-1.7\n" + payload["html"].encode(), deepcopy(self.render_checks)

    def action(self, action, version, expected=200, **kwargs):
        response = self.client.post(self.path, headers=self.staff, json={"action": action, "version": version, **kwargs})
        self.assertEqual(response.status_code, expected, response.text)
        if expected == 200:
            self.assertIn("no-store", response.headers["Cache-Control"])
            return response.json()
        return response

    def prepare(self):
        return self.action("prepare", 0)

    def save(self, composition, version=1, expected=200):
        return self.action("save", version, expected=expected, composition=composition)

    def preview(self, version=1, expected=200):
        response = self.client.post(self.path + "/preview", headers=self.staff, json={"version": version})
        self.assertEqual(response.status_code, expected, response.text[:500])
        if expected == 200:
            self.assertTrue(response.content.startswith(b"%PDF-"))
            self.assertIn("no-store", response.headers["Cache-Control"])
        return response

    def approve(self, version=1):
        self.preview(version)
        return self.action("approve", version)

    def current(self):
        with connect() as db:
            return physical.edition(db, self.digest["id"])

    def version(self, number=1):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_print_versions WHERE digest_id=%s AND version=%s",
                              (self.digest["id"], number)).fetchone()

    def due(self):
        with connect() as db:
            db.execute("UPDATE newsletter_print_editions SET available_at=clock_timestamp()-interval '1 minute' WHERE digest_id=%s",
                       (self.digest["id"],))

    def ready(self):
        self.prepare()
        self.approve()
        self.weekly["status"] = "published"
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["artifact_version"], 1)
        return self.version()

    def selected_composition(self):
        state = self.prepare()
        candidate = next(c for c in state["candidates"] if c["id"] == self.main["id"])
        composition = state["composition"]
        for item in [*composition["highlights"], composition["knowledge"]["study"]]:
            item.update(image_url="", image_alt="", caption="")
        composition["articles"] = [{"id": candidate["id"], "slot": "front-lead", "headline": "Manual short headline",
            "body": "Manual short copy preserving 37 cases.", "source": candidate["source"],
            "image_url": candidate["images"][0]["url"], "image_alt": "Manual alt", "caption": "WHO credit"}]
        return composition

    def test_prepare_uses_current_issue_membership_and_copy_without_selecting_articles(self):
        state = self.prepare()
        self.assertEqual(state["version"], 1)
        self.assertEqual(state["composition"]["articles"], [])
        self.assertEqual(state["composition"]["title"], self.weekly["title"])
        self.assertEqual(state["composition"]["opening"], "Current editorial opening with 37 cases.")
        self.assertEqual(state["composition"]["knowledge"]["medical"]["body"], "")
        self.assertEqual({c["id"] for c in state["candidates"]}, {self.main["id"], self.study["id"]})
        candidate = next(c for c in state["candidates"] if c["id"] == self.main["id"])
        self.assertEqual(candidate["body"], "Current complete edited article, 37 cases and qualifications.")
        self.assertEqual(candidate["images"][0]["caption"], "WHO & team")
        self.assertEqual(self.version()["sources"]["weekly_html"], self.weekly["html"])
        self.assertEqual(self.version()["sources"]["weekly_updated_at"], self.weekly["updated_at"])
        self.assertTrue(self.version()["dictionaries"])
        self.assertFalse(self.render_calls)

    def test_prepare_preserves_all_overfull_digital_highlights_and_surveillance_for_editing(self):
        highlights = [{"headline": f"Digital highlight {i}", "body": f"Complete qualification {i}", "source": "منظمة الصحة العالمية"}
                      for i in range(8)]
        rows = [{"disease": f"Disease {i}", "place": f"Place {i}", "figure": f"{i} reports"} for i in range(9)]
        self.weekly["html"] = ("<p>Complete editorial opening.</p><h2>أبرز أخبار الأسبوع</h2><ol>"
            + "".join(f'<li><strong><a href="{self.main["source_url"]}">{item["headline"]}</a></strong><br>{item["body"]}</li>'
                      for item in highlights)
            + "</ol><h2>رصد الأوبئة</h2><table>"
            + "".join(f'<tr><td>{row["disease"]}</td><td>{row["place"]}</td><td>{row["figure"]}</td></tr>' for row in rows)
            + "</table>" + digest.article_section([self.main, self.study]))
        state = self.prepare()
        composition = state["composition"]
        self.assertEqual([{key: item[key] for key in ("headline", "body", "source")}
                          for item in composition["highlights"]], highlights)
        highlights = deepcopy(composition["highlights"])
        self.assertEqual(composition["surveillance"], rows)
        self.assertEqual(composition["articles"], [])
        self.assertEqual(self.version()["sources"]["weekly_html"], self.weekly["html"])
        self.preview(expected=422)
        self.action("approve", 1, expected=422)
        self.assertFalse(self.render_calls)
        composition["opening"] = "Edited opening; all overfull blocks retained for review"
        state = self.save(composition)
        self.assertEqual(state["version"], 2)
        self.assertEqual(state["composition"]["highlights"], highlights)
        self.assertEqual(state["composition"]["surveillance"], rows)
        self.preview(2, expected=422)
        self.assertIsNone(self.version(2)["frozen_html"])
        composition["highlights"] = highlights[:5]
        self.save(composition, version=2)
        self.approve(3)
        self.assertEqual(self.current()["requested_version"], 3)
        self.assertEqual(self.version()["composition"]["highlights"], highlights)
        self.assertEqual(self.version()["composition"]["surveillance"], rows)

    def test_preview_accepts_all_surveillance_rows_without_reducing_them(self):
        composition = self.prepare()["composition"]
        version = 1
        for highlights, rows, status in ((6, 0, 422), (5, 7, 200), (5, 26, 200)):
            with self.subTest(highlights=highlights, rows=rows):
                composition["highlights"] = [{"headline": f"Highlight {i}", "body": f"Saved copy {i}"} for i in range(highlights)]
                composition["surveillance"] = [{"disease": f"Disease {i}", "place": "Place", "figure": "37 cases"}
                                               for i in range(rows)]
                state = self.save(composition, version=version)
                version = state["version"]
                self.assertEqual(len(state["composition"]["highlights"]), highlights)
                self.assertEqual(len(state["composition"]["surveillance"]), rows)
                self.preview(version, expected=status)
                if status == 422:
                    self.action("approve", version, expected=422)
                    self.assertIsNone(self.version(version)["frozen_html"])
                    self.assertFalse(self.render_calls)
                else:
                    self.action("approve", version)
                    self.assertIsNotNone(self.version(version)["approved_at"])

    def test_manual_surveillance_notes_and_format_survive_save_preview_and_new_version(self):
        composition = self.prepare()["composition"]
        composition.update(surveillance_note="Saved report. " * 1500 + "\nhttps://who.test/report",
                           surveillance_format="cumulative",
                           surveillance=[{"place": "Country", "disease": "Disease", "figure": "37 suspected cases\n2 deaths"}])
        self.save(composition)
        self.approve(2)
        frozen = self.version(2)
        self.assertEqual(frozen["composition"]["surveillance_note"], composition["surveillance_note"])
        self.assertGreater(len(frozen["composition"]["surveillance_note"]), 20000)
        self.assertEqual(self.client.get(self.path, headers=self.staff).json()["composition"]["surveillance_format"], "cumulative")
        composition["surveillance_note"] = "Human correction; retain previous preview."
        self.save(composition, version=2)
        self.assertEqual(self.version(2), frozen)
        self.assertEqual(self.version(3)["composition"]["surveillance_note"], composition["surveillance_note"])

    def test_legacy_optional_defaults_do_not_mutate_get_or_create_a_noop_version(self):
        with connect() as db:
            composition, sources, dictionaries = physical.prepare_inputs(db, self.digest, self.weekly)
            composition.pop("surveillance_note")
            composition.pop("surveillance_format")
            physical.save_version(db, self.digest, None, composition, sources, dictionaries)
        original = self.version()
        self.assertEqual(self.client.get(self.path, headers=self.staff).json()["composition"], composition)
        self.assertEqual(self.save(composition)["version"], 1)
        self.assertEqual(self.save({**composition, "surveillance_note": "", "surveillance_format": "legacy"})["version"], 1)
        self.assertEqual(self.version(), original)
        edited = {**composition, "surveillance_note": "Human source correction", "surveillance_format": "cumulative"}
        self.assertEqual(self.save(edited)["version"], 2)
        self.assertEqual(self.version(), original)
        self.assertEqual(self.version(2)["composition"]["surveillance_note"], "Human source correction")
        self.assertEqual(self.save({**edited, "surveillance_note": ""}, version=2)["version"], 3)
        self.assertEqual(self.version(3)["composition"]["surveillance_note"], "")

    def test_current_ghost_issue_identity_must_match_digest(self):
        self.weekly["id"] = uuid4().hex[:24]
        self.action("prepare", 0, expected=404)
        self.assertIsNone(self.current())
        self.weekly["id"] = self.digest["ghost_id"]
        self.weekly["type"] = "page"
        self.action("prepare", 0, expected=404)
        self.assertIsNone(self.current())

    def test_nonpublic_or_missing_articles_are_not_candidates(self):
        self.posts[self.main["ghost_id"]]["status"] = "scheduled"
        self.posts.pop(self.study["ghost_id"])
        state = self.prepare()
        self.assertEqual(state["candidates"], [])
        self.assertEqual(state["composition"]["articles"], [])

    def test_candidate_without_existing_image_is_offered_without_fabricated_fallback(self):
        self.posts[self.main["ghost_id"]]["feature_image"] = None
        state = self.prepare()
        candidate = next(c for c in state["candidates"] if c["id"] == self.main["id"])
        self.assertEqual(candidate["images"], [])
        self.assertEqual(state["composition"]["articles"], [])
        self.assertFalse(self.image_requests)
        self.assertFalse(self.render_calls)

    def test_save_is_optimistic_idempotent_and_retains_prior_approved_version(self):
        state = self.prepare()
        self.approve()
        old = self.version()
        self.assertEqual(self.save(state["composition"])["version"], 1)
        self.assertEqual(self.version(), old)
        composition = deepcopy(state["composition"])
        composition["opening"] = "Manually revised opening"
        saved = self.save(composition)
        self.assertEqual(saved["version"], 2)
        self.assertIsNone(saved["approved_version"])
        self.assertEqual(self.version(), old)
        self.assertEqual(self.version(2)["composition"], composition)
        self.assertEqual(self.version(2)["sources"], old["sources"])
        self.assertEqual(self.version(2)["dictionaries"], old["dictionaries"])
        self.assertIsNone(self.version(2)["frozen_html"])
        self.save(composition, version=1, expected=409)
        self.action("approve", 1, expected=409)
        self.preview(1, expected=409)

    def test_edit_to_unpublished_waiting_approval_cancels_only_old_request_and_needs_fresh_approval(self):
        state = self.prepare()
        self.approve()
        approved = self.version()
        self.assertEqual(self.current()["requested_version"], 1)
        self.save(state["composition"])
        self.assertEqual(self.current()["requested_version"], 1, "An unchanged save must keep the waiting request")
        composition = deepcopy(state["composition"])
        composition["opening"] = "Corrected copy after the first waiting approval"
        saved = self.save(composition)
        self.assertEqual(saved["version"], 2)
        self.assertIsNone(saved["approved_version"])
        self.assertEqual(self.current()["status"], "idle")
        self.assertIsNone(self.current()["requested_version"])
        self.assertEqual(self.version(), approved)
        self.assertIsNone(self.version(2)["frozen_html"])
        self.assertIsNone(self.version(2)["approved_at"])
        self.weekly["status"] = "published"
        self.due()
        self.assertFalse(physical.process_export(), "Publication must not export the superseded approval")
        self.action("approve", 2, expected=422)
        self.preview(2)
        self.assertFalse(physical.process_export(), "The new preview alone is not approval")
        self.action("approve", 2)
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["artifact_version"], 2)
        self.assertEqual(self.version(), approved)
        self.assertIn("Corrected copy after the first waiting approval", bytes(self.version(2)["artifact"]).decode())

    def test_reprepare_unpublished_waiting_approval_keeps_history_and_queues_only_new_approval(self):
        self.prepare()
        self.approve()
        approved = self.version()
        self.weekly["title"] = "Current digital correction before publication"
        state = self.action("prepare", 1)
        self.assertEqual(state["version"], 2)
        self.assertEqual(state["composition"]["title"], self.weekly["title"])
        self.assertEqual(self.current()["status"], "idle")
        self.assertIsNone(self.current()["requested_version"])
        self.assertEqual(self.version(), approved)
        self.action("approve", 2, expected=422)
        self.approve(2)
        self.assertEqual(self.current()["requested_version"], 2)
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["status"], "queued")
        self.assertEqual(self.current()["attempts"], 0)
        self.assertIsNone(self.current()["artifact_version"])
        self.weekly["status"] = "published"
        self.due()
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["artifact_version"], 2)
        self.assertEqual(self.version(), approved)

    def test_unoffered_candidate_or_image_cannot_be_saved(self):
        composition = self.selected_composition()
        article = composition["articles"][0]
        for change in ({"id": self.unrelated["id"]}, {"image_url": "https://news.test/content/images/unoffered.png"},
                       {"image_url": "https://external.test/photo.png"}, {"image_url": "", "caption": "Credit"}):
            invalid = deepcopy(composition)
            invalid["articles"][0].update(change)
            with self.subTest(change=change):
                self.save(invalid, expected=422)
                self.assertEqual(self.current()["current_version"], 1)
        self.assertEqual(article["id"], self.main["id"])

    def test_approval_requires_successful_preview_of_exact_version(self):
        self.prepare()
        self.action("approve", 1, expected=422)
        self.render_error = HTTPException(422, "Two-sided layout overflows")
        self.preview(expected=422)
        self.assertIsNone(self.version()["frozen_html"])
        self.action("approve", 1, expected=422)
        self.render_error = None
        self.approve()
        first = self.version()
        self.action("approve", 1)
        self.assertEqual(self.version(), first)

    def test_overflow_preview_does_not_freeze_approve_or_queue_export(self):
        self.prepare()
        before = self.version()
        self.render_checks = {"pages": 2, "fits": False, "layout_errors": ["Text/image overflow; shorten or rearrange explicitly"]}
        response = self.preview()
        self.assertEqual(response.headers["X-EpiNews-Print-Fits"], "false")
        self.assertIn("overflow", response.headers["X-EpiNews-Print-Warning"])
        self.assertEqual(self.version(), before)
        self.assertEqual(self.current()["status"], "idle")
        self.action("approve", 1, expected=422)
        self.action("export", 1, expected=422, replace=False)
        self.assertFalse(physical.process_export())
        self.assertEqual(self.render_calls[-1][1]["preview"], True)
        self.render_checks = deepcopy(CHECKS)
        response = self.preview()
        self.assertEqual(response.headers["X-EpiNews-Print-Fits"], "true")
        self.assertNotIn("X-EpiNews-Print-Warning", response.headers)
        self.action("approve", 1)
        self.assertIsNotNone(self.version()["approved_at"])

    def test_selected_images_are_loaded_once_and_embedded_in_frozen_preview(self):
        composition = self.selected_composition()
        self.save(composition)
        self.preview(2)
        frozen = self.version(2)
        self.assertIn("data:image/png;base64," + base64.b64encode(PNG).decode(), frozen["frozen_html"])
        self.assertIn("Manual short copy preserving 37 cases.", frozen["frozen_html"])
        self.assertEqual(frozen["html_sha256"], sha256(frozen["frozen_html"].encode()).hexdigest())
        self.assertEqual(frozen["preview_checks"], CHECKS)
        self.assertEqual(len(self.image_requests), 1)
        self.image_bytes = b"now corrupt"
        self.posts[self.main["ghost_id"]]["feature_image_caption"] = "Changed online"
        self.preview(2)
        self.assertEqual(self.version(2), frozen)
        self.assertEqual(len(self.image_requests), 1)
        self.assertEqual(sum(path == "/html" for path, _ in self.render_calls), 1)

    def test_imageless_selection_can_freeze_and_approve_but_selected_image_failures_cannot(self):
        composition = self.selected_composition()
        composition["articles"][0].update(image_url="", image_alt="", caption="")
        self.save(composition)
        self.preview(2)
        self.action("approve", 2)
        imageless = self.version(2)
        self.assertEqual(self.image_requests, [])
        self.assertEqual(self.render_calls[0][1]["images"], {})
        composition["articles"][0]["image_url"] = self.posts[self.main["ghost_id"]]["feature_image"]
        self.save(composition, version=2)
        self.image_status = 404
        self.preview(3, expected=422)
        self.assertIsNone(self.version(3)["frozen_html"])
        self.action("approve", 3, expected=422)
        self.image_status, self.image_bytes = 200, b"not an image"
        self.preview(3, expected=502)
        self.assertIsNone(self.version(3)["frozen_html"])
        self.action("approve", 3, expected=422)
        self.assertEqual(self.version(2), imageless)

    def test_approval_first_waits_for_publication_without_spending_attempts(self):
        self.prepare()
        self.approve()
        before = self.version()
        self.render_calls.clear()
        for status in ("draft", "scheduled", "unknown"):
            with self.subTest(status=status):
                self.weekly["status"] = status
                self.due()
                self.assertTrue(physical.process_export())
                self.assertEqual(self.current()["status"], "queued")
                self.assertEqual(self.current()["attempts"], 0)
                self.assertIsNone(self.current()["artifact_version"])
                self.assertEqual(self.version(), before)
                self.assertFalse(self.render_calls)
                self.action("export", 1, expected=422, replace=False)
        self.weekly["status"] = "published"
        self.due()
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["status"], "ready")

    def test_publication_first_still_requires_manual_approval(self):
        self.weekly["status"] = "published"
        self.prepare()
        self.assertFalse(physical.process_export())
        self.preview()
        self.assertFalse(physical.process_export())
        self.action("export", 1, expected=422, replace=False)
        self.action("approve", 1)
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["artifact_version"], 1)

    def test_exports_use_frozen_html_and_copies_across_failure_and_retry(self):
        composition = self.selected_composition()
        self.save(composition)
        self.approve(2)
        approved = self.version(2)
        self.weekly.update(status="published", title="Changed digital title", html="Changed digital body")
        self.posts[self.main["ghost_id"]].update(title="Changed article", html="Changed article body")
        self.image_bytes = b"changed image"
        self.render_calls.clear()
        self.render_error = HTTPException(503, "Synthetic renderer unavailable")
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["status"], "failed")
        self.assertEqual(self.current()["attempts"], 1)
        self.assertIsNone(self.version(2)["artifact"])
        self.assertFalse(physical.process_export(), "Cooldown must prevent an immediate automatic retry")
        self.render_error = None
        self.due()
        self.assertTrue(physical.process_export())
        self.assertEqual(self.render_calls, [("/render", {"html": approved["frozen_html"]})] * 2)
        self.assertEqual(self.version(2)["composition"], composition)
        self.assertEqual(self.version(2)["frozen_html"], approved["frozen_html"])
        self.assertEqual(self.version(2)["artifact_sha256"], sha256(bytes(self.version(2)["artifact"])).hexdigest())

    def test_repeated_export_is_idempotent_and_never_renders_again(self):
        original = self.ready()
        current = self.current()
        self.render_calls.clear()
        for replace in (False, True, False):
            self.action("export", 1, replace=replace)
            self.assertFalse(physical.process_export())
            self.assertEqual(self.current(), current)
            self.assertEqual(self.version(), original)
        self.assertFalse(self.render_calls)

    def test_failed_replacement_keeps_old_download_then_success_switches_atomically(self):
        original = self.ready()
        original_pdf = bytes(original["artifact"])
        composition = deepcopy(original["composition"])
        composition["opening"] = "Explicit replacement copy"
        self.save(composition)
        self.approve(2)
        self.assertEqual(self.current()["status"], "ready")
        self.assertIsNone(self.current()["requested_version"])
        self.action("export", 2, expected=409, replace=False)
        self.action("export", 2, replace=True)
        self.render_error = HTTPException(422, "Synthetic replacement layout error")
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["artifact_version"], 1)
        self.assertEqual(self.client.get(self.public + ".pdf").content, original_pdf)
        self.assertIsNone(self.version(2)["artifact"])
        self.assertEqual(self.current()["error"], "Synthetic replacement layout error")
        def during_render():
            self.assertEqual(self.current()["status"], "rendering")
            self.assertEqual(self.current()["artifact_version"], 1)
            self.assertEqual(self.client.get(self.public + ".pdf").content, original_pdf)
        self.render_hook = during_render
        self.render_error = None
        self.due()
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["artifact_version"], 2)
        replacement = self.version(2)
        self.assertEqual(self.client.get(self.public + ".pdf").content, bytes(replacement["artifact"]))
        self.assertNotEqual(bytes(replacement["artifact"]), original_pdf)
        self.assertEqual(self.version(), original)

    def test_edit_during_render_never_mixes_composition_versions(self):
        self.prepare()
        self.approve()
        self.weekly["status"] = "published"
        frozen = self.version()
        def edit():
            composition = deepcopy(frozen["composition"])
            composition["opening"] = "Newer unapproved edit during rendering"
            self.assertEqual(self.save(composition)["version"], 2)
        self.render_hook = edit
        self.assertTrue(physical.process_export())
        current = self.current()
        self.assertEqual((current["current_version"], current["artifact_version"]), (2, 1))
        self.assertIsNone(self.version(2)["approved_at"])
        self.assertIsNone(self.version(2)["artifact"])
        self.assertEqual(bytes(self.version()["artifact"]), b"%PDF-1.7\n" + frozen["frozen_html"].encode())

    def test_edit_during_preview_cannot_freeze_stale_version(self):
        state = self.prepare()
        def edit():
            composition = deepcopy(state["composition"])
            composition["opening"] = "Concurrent editor revision"
            self.save(composition)
        self.render_hook = edit
        self.preview(expected=409)
        self.assertIsNone(self.version()["frozen_html"])
        self.assertIsNone(self.version(2)["frozen_html"])
        self.action("approve", 2, expected=422)

    def test_stale_claim_or_expired_lease_cannot_activate_artifact(self):
        self.prepare()
        self.approve()
        self.weekly["status"] = "published"
        for steal in (True, False):
            with self.subTest(stolen_token=steal):
                def invalidate():
                    with connect() as db:
                        if steal:
                            db.execute("UPDATE newsletter_print_editions SET claim_token=%s WHERE digest_id=%s",
                                       (uuid4(), self.digest["id"]))
                        else:
                            db.execute("UPDATE newsletter_print_editions SET lease_until=clock_timestamp()-interval '1 second' WHERE digest_id=%s",
                                       (self.digest["id"],))
                self.render_hook = invalidate
                self.assertTrue(physical.process_export())
                self.assertIsNone(self.current()["artifact_version"])
                self.assertIsNone(self.version()["artifact"])
                with connect() as db:
                    db.execute("UPDATE newsletter_print_editions SET lease_until=clock_timestamp()-interval '1 second' WHERE digest_id=%s",
                               (self.digest["id"],))
        self.assertTrue(physical.process_export(), "Expired claim must be recoverable by a later worker")
        self.assertEqual(self.current()["artifact_version"], 1)

    def test_session_lock_prevents_second_exporter(self):
        self.prepare()
        self.approve()
        self.weekly["status"] = "published"
        with connect() as db:
            db.execute("SELECT pg_advisory_lock(710310)")
            try:
                self.assertFalse(physical.process_export())
                self.assertEqual(self.current()["status"], "queued")
            finally:
                db.execute("SELECT pg_advisory_unlock(710310)")
        self.assertTrue(physical.process_export())

    def test_exhausted_failures_wait_for_explicit_retry(self):
        self.prepare()
        self.approve()
        self.weekly["status"] = "published"
        self.render_error = HTTPException(503, "Sensitive upstream error must not leak")
        for attempt in range(1, 4):
            self.due()
            self.assertTrue(physical.process_export())
            self.assertEqual(self.current()["attempts"], attempt)
            self.assertEqual(self.current()["status"], "failed")
        self.due()
        self.assertFalse(physical.process_export())
        state = self.client.get(self.path, headers=self.staff).json()
        self.assertEqual(state["export"]["status"], "failed")
        self.assertTrue(state["export"]["error"])
        self.assertNotIn("Sensitive", state["export"]["error"])
        self.render_error = None
        self.action("export", 1, replace=False)
        self.assertEqual(self.current()["attempts"], 0)
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["status"], "ready")

    def test_publication_removed_during_render_does_not_activate(self):
        self.prepare()
        self.approve()
        approved = self.version()
        self.weekly["status"] = "published"
        self.render_hook = lambda: self.weekly.update(status="draft")
        self.assertTrue(physical.process_export())
        self.assertIsNone(self.current()["artifact_version"])
        self.assertIsNone(self.version()["artifact"])
        self.assertEqual(self.current()["status"], "queued")
        self.assertEqual(self.current()["attempts"], 0)
        self.assertEqual(self.current()["requested_version"], 1)
        self.assertIsNone(self.current()["error"])
        self.assertIsNone(self.current()["claim_token"])
        self.assertIsNone(self.current()["lease_until"])
        self.assertEqual(self.version(), approved)
        self.assertEqual(self.client.get(self.public).status_code, 404)
        self.weekly["status"] = "published"
        self.due()
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["artifact_version"], 1)

    def test_unpublication_after_two_render_failures_requeues_same_inputs_without_exhausting_attempts(self):
        composition = self.selected_composition()
        self.save(composition)
        self.approve(2)
        approved = self.version(2)
        self.weekly["status"] = "published"
        self.render_calls.clear()
        self.render_error = HTTPException(503, "Synthetic retryable render failure")
        for attempt in (1, 2):
            self.due()
            self.assertTrue(physical.process_export())
            self.assertEqual(self.current()["attempts"], attempt)
            self.assertEqual(self.current()["status"], "failed")
        self.render_error = None
        self.render_hook = lambda: self.weekly.update(status="scheduled")
        self.due()
        self.assertTrue(physical.process_export())
        waiting = self.current()
        self.assertEqual(waiting["status"], "queued")
        self.assertEqual(waiting["attempts"], 2)
        self.assertEqual(waiting["requested_version"], 2)
        self.assertIsNone(waiting["artifact_version"])
        self.assertIsNone(waiting["error"])
        self.assertIsNone(waiting["claim_token"])
        self.assertIsNone(waiting["lease_until"])
        self.assertEqual(self.version(2), approved)
        expected_calls = [("/render", {"html": approved["frozen_html"]})] * 3
        self.assertEqual(self.render_calls, expected_calls)
        self.due()
        self.assertTrue(physical.process_export(), "An unpublished retry must remain waiting")
        self.assertEqual(self.current()["attempts"], 2)
        self.assertEqual(self.version(2), approved)
        self.assertEqual(self.render_calls, expected_calls)
        self.weekly["status"] = "published"
        self.due()
        self.assertTrue(physical.process_export(), "Publication must allow the remaining render attempt")
        self.assertEqual(self.current()["status"], "ready")
        self.assertEqual(self.current()["artifact_version"], 2)
        self.assertEqual(self.current()["attempts"], 2)
        self.assertEqual(self.version(2)["composition"], approved["composition"])
        self.assertEqual(self.version(2)["frozen_html"], approved["frozen_html"])
        self.assertEqual(self.render_calls, expected_calls + [("/render", {"html": approved["frozen_html"]})])

    def test_publication_failure_or_identity_change_cannot_create_export(self):
        self.prepare()
        self.approve()
        self.weekly["status"] = "published"
        self.ghost_error = ServiceError("Synthetic Ghost read failure")
        self.render_calls.clear()
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["status"], "failed")
        self.assertFalse(self.render_calls)
        self.ghost_error = None
        self.weekly["id"] = uuid4().hex[:24]
        self.due()
        self.assertTrue(physical.process_export())
        self.assertIsNone(self.current()["artifact_version"])
        self.assertEqual(self.current()["attempts"], 2)

    def test_removed_ghost_issue_has_no_public_download_and_export_records_failure(self):
        self.prepare()
        self.approve()
        self.weekly = None
        self.assertTrue(physical.process_export())
        self.assertEqual(self.current()["status"], "failed")
        self.assertIsNone(self.version()["artifact"])
        for suffix in ("", ".pdf"):
            response = self.client.get(self.public + suffix)
            self.assertEqual(response.status_code, 404)
            self.assertIn("no-store", response.headers["Cache-Control"])

    def test_public_api_has_no_auth_but_requires_exact_managed_published_identity(self):
        self.assertEqual(self.client.get(self.public).status_code, 404)
        self.assertEqual(self.client.get(self.public + ".pdf").status_code, 404)
        saved = self.ready()
        for suffix in ("", ".pdf"):
            response = self.client.get(self.public + suffix)
            self.assertEqual(response.status_code, 200, response.text[:100])
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            if suffix:
                self.assertEqual(response.content, bytes(saved["artifact"]))
                self.assertEqual(response.headers["Content-Type"], "application/pdf")
                self.assertIn("attachment;", response.headers["Content-Disposition"])
            else:
                self.assertEqual(response.json(), {"available": True, "download_url": self.public + ".pdf"})
        unknown = "/api/public/weekly/" + uuid4().hex[:24] + "/print"
        self.assertEqual(self.client.get(unknown).status_code, 404)
        self.assertEqual(self.client.get(unknown + ".pdf").status_code, 404)
        for change in ({"status": "draft"}, {"status": "scheduled"}, {"status": "unknown"},
                       {"visibility": "members"}, {"visibility": "paid"}, {"id": uuid4().hex[:24]}, {"type": "page"}):
            old = deepcopy(self.weekly)
            with self.subTest(change=change):
                self.weekly.update(change)
                for suffix in ("", ".pdf"):
                    response = self.client.get(self.public + suffix)
                    self.assertEqual(response.status_code, 404, response.text)
                    self.assertIn("no-store", response.headers["Cache-Control"])
                self.weekly = old

    def test_staff_api_requires_token_and_valid_ids(self):
        self.assertEqual(self.client.get(self.path).status_code, 401)
        self.assertEqual(self.client.post(self.path, json={"action": "prepare", "version": 0}).status_code, 401)
        self.assertEqual(self.client.post(self.path + "/preview", json={"version": 1}).status_code, 401)
        self.assertEqual(self.client.get(self.path.replace(self.weekly["id"], "invalid"), headers=self.staff).status_code, 422)
        self.action("prepare", False, expected=422)
        self.action("prepare", 0, expected=422, unexpected=True)

    def test_corrupted_artifact_hash_blocks_download_without_returning_pdf_bytes(self):
        self.ready()
        with connect() as db, db.transaction():
            # Model storage corruption; ordinary writes are covered by immutable-row tests.
            db.execute("ALTER TABLE newsletter_print_versions DISABLE TRIGGER newsletter_print_frozen")
            db.execute("UPDATE newsletter_print_versions SET artifact_sha256=%s WHERE digest_id=%s",
                       ("0" * 64, self.digest["id"]))
            db.execute("ALTER TABLE newsletter_print_versions ENABLE TRIGGER newsletter_print_frozen")
        response = self.client.get(self.public + ".pdf")
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.content.startswith(b"%PDF-"))
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_publication_read_failure_blocks_public_endpoints_with_no_store(self):
        self.ready()
        self.ghost_error = ServiceError("Synthetic unavailable publication state")
        for suffix in ("", ".pdf"):
            with self.subTest(suffix=suffix):
                response = self.client.get(self.public + suffix)
                self.assertGreaterEqual(response.status_code, 500)
                self.assertFalse(response.content.startswith(b"%PDF-"))
                self.assertIn("no-store", response.headers.get("Cache-Control", ""))

    def test_artifact_write_failure_rolls_back_replacement_pointer(self):
        original = self.ready()
        composition = deepcopy(original["composition"])
        composition["opening"] = "Replacement with simulated persistence failure"
        self.save(composition)
        self.approve(2)
        self.action("export", 2, replace=True)
        with connect() as db:
            db.execute("""CREATE FUNCTION reject_print_artifact() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN IF NEW.version=2 AND NEW.artifact IS NOT NULL THEN
                RAISE EXCEPTION 'Synthetic artifact persistence failure'; END IF; RETURN NEW; END $$;
                CREATE TRIGGER reject_print_artifact BEFORE UPDATE ON newsletter_print_versions
                FOR EACH ROW EXECUTE FUNCTION reject_print_artifact()""")
        try:
            with self.assertRaisesRegex(psycopg.Error, "Synthetic artifact persistence failure"):
                physical.process_export()
            self.assertEqual(self.current()["artifact_version"], 1)
            self.assertIsNone(self.version(2)["artifact"])
            self.assertEqual(self.client.get(self.public + ".pdf").content, bytes(original["artifact"]))
        finally:
            with connect() as db:
                db.execute("DROP TRIGGER reject_print_artifact ON newsletter_print_versions; DROP FUNCTION reject_print_artifact()")

    def test_initialize_is_additive_idempotent_and_retains_approved_artifact(self):
        # Simulate first upgrade on a populated digital schema, then repeated startup.
        with connect() as db:
            db.execute("DROP TABLE newsletter_print_versions, newsletter_print_editions")
        initialize()
        self.assertEqual(self.digital_rows(), self.digital_before)
        saved = self.ready()
        current = self.current()
        initialize()
        initialize()
        self.assertEqual(self.version(), saved)
        self.assertEqual(self.current(), current)
        self.assertEqual(self.client.get(self.public + ".pdf").content, bytes(saved["artifact"]))

    def test_schema_constraints_reject_invalid_shapes_identity_and_unapproved_artifact(self):
        self.prepare()
        for statement, params in (
            ("UPDATE newsletter_print_editions SET status='invented' WHERE digest_id=%s", (self.digest["id"],)),
            ("UPDATE newsletter_print_editions SET current_version=-1 WHERE digest_id=%s", (self.digest["id"],)),
            ("INSERT INTO newsletter_print_editions(digest_id) VALUES (%s)", (999999,)),
            ("UPDATE newsletter_print_versions SET approved_at=now() WHERE digest_id=%s", (self.digest["id"],)),
            ("UPDATE newsletter_print_versions SET artifact=%s,artifact_sha256='hash' WHERE digest_id=%s", (b"%PDF-", self.digest["id"])),
            ("INSERT INTO newsletter_print_versions(digest_id,version,composition,sources,dictionaries) VALUES (%s,0,'{}','{}','{}')", (self.digest["id"],)),
            ("INSERT INTO newsletter_print_versions(digest_id,version,composition,sources,dictionaries) VALUES (%s,2,'[]','{}','{}')", (self.digest["id"],)),
            ("INSERT INTO newsletter_print_versions(digest_id,version,composition,sources,dictionaries) VALUES (%s,2,'{}','[]','{}')", (self.digest["id"],)),
            ("INSERT INTO newsletter_print_versions(digest_id,version,composition,sources,dictionaries) VALUES (%s,2,'{}','{}','[]')", (self.digest["id"],)),
            ("INSERT INTO newsletter_print_versions(digest_id,version,composition,sources,dictionaries) VALUES (%s,1,'{}','{}','{}')", (self.digest["id"],)),
        ):
            with self.subTest(statement=statement), connect() as db, self.assertRaises(psycopg.IntegrityError):
                db.execute(statement, params)

    def test_schema_keeps_copy_preview_approval_artifact_and_history_immutable(self):
        self.prepare()
        for field, value in (("composition", Jsonb({"title": "Overwrite"})), ("sources", Jsonb({})),
                             ("dictionaries", Jsonb({})), ("version", 99), ("digest_id", 999999),
                             ("created_at", "2000-01-01T00:00:00Z")):
            with self.subTest(field=field), connect() as db, self.assertRaisesRegex(psycopg.Error, "immutable"):
                db.execute(sql.SQL("UPDATE newsletter_print_versions SET {}=%s WHERE digest_id=%s").format(sql.Identifier(field)),
                           (value, self.digest["id"]))
        self.preview()
        for field, value in (("frozen_html", "Changed HTML"), ("html_sha256", "0" * 64),
                             ("template_version", "changed"), ("preview_checks", Jsonb({"changed": True}))):
            with self.subTest(field=field), connect() as db, self.assertRaisesRegex(psycopg.Error, "immutable"):
                db.execute(sql.SQL("UPDATE newsletter_print_versions SET {}=%s WHERE digest_id=%s").format(sql.Identifier(field)),
                           (value, self.digest["id"]))
        self.action("approve", 1)
        with connect() as db, self.assertRaisesRegex(psycopg.Error, "immutable"):
            db.execute("UPDATE newsletter_print_versions SET approved_at=NULL WHERE digest_id=%s", (self.digest["id"],))
        self.weekly["status"] = "published"
        self.assertTrue(physical.process_export())
        for field, value in (("artifact", b"%PDF-changed"), ("artifact_sha256", "0" * 64),
                             ("artifact_checks", Jsonb({"changed": True}))):
            with self.subTest(field=field), connect() as db, self.assertRaisesRegex(psycopg.Error, "immutable"):
                db.execute(sql.SQL("UPDATE newsletter_print_versions SET {}=%s WHERE digest_id=%s").format(sql.Identifier(field)),
                           (value, self.digest["id"]))
        with connect() as db, self.assertRaisesRegex(psycopg.Error, "retained"):
            db.execute("DELETE FROM newsletter_print_versions WHERE digest_id=%s", (self.digest["id"],))


if __name__ == "__main__":
    unittest.main()
