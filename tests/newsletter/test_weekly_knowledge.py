"""Frozen supporting evidence, grounded copy and resumable weekly acquisition."""

from copy import deepcopy
from datetime import date, datetime
import json
import os
import unittest
from unittest.mock import patch

import httpx

from newsletter import weekly_knowledge as knowledge
from newsletter.services import ServiceError


class CuratedKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.week = (2026, 40, date(2026, 10, 4), date(2026, 10, 10))
        self.entries = [
            self.entry("medical-a", "medical"), self.entry("medical-b", "medical"),
            self.entry("autumn-a", "seasonal", months=[10]),
            self.entry("autumn-b", "seasonal", months=[10]),
            self.entry("winter", "seasonal", months=[1]),
            self.entry("history", "history", event_date="1900-10-05"),
        ]
        self.catalog = {"version": 1, "entries": self.entries}

    @staticmethod
    def entry(identity, kind, **extra):
        return {"id": identity, "kind": kind, "body": "Saved editorial copy " + identity,
                "source_title": "Editorial source", "source_url": "https://who.int/" + identity, **extra}

    def select(self, previous=None):
        with patch.object(knowledge, "load_catalog", return_value=self.catalog):
            return knowledge.select_curated(self.week, previous)

    def test_loader_preserves_complete_catalog_and_rejects_invalid_entries(self):
        with patch.object(knowledge.Path, "read_text", return_value=json.dumps(self.catalog)):
            self.assertEqual(knowledge.load_catalog(), self.catalog)
        invalid = [
            {**self.entries[0], "id": ""},
            {**self.entries[0], "body": " "},
            {**self.entries[0], "body": "x" * 351},
            {**self.entries[0], "source_url": "http://who.int/a"},
            {**self.entries[0], "source_url": "https://user:secret@who.int/a"},
            {**self.entries[0], "source_url": "https://"},
            {**self.entries[0], "source_url": "https://who.int/\n"},
            {**self.entries[0], "months": [10]},
            {**self.entries[0], "kind": "unknown"},
            *({**self.entries[2], "months": value} for value in ([], [0], [13], [True], [10, 10], "10")),
            *({**self.entries[-1], "event_date": value}
              for value in ("1900-02-29", "19001005", None)),
        ]
        catalogs = [{"version": True, "entries": []}, {"version": 2, "entries": []},
                    {"version": 1, "entries": {}}, [], {"version": 1},
                    {"version": 1, "entries": [self.entries[0], self.entries[0]]}]
        catalogs.extend({"version": 1, "entries": [item]} for item in invalid)
        for catalog in catalogs:
            with self.subTest(catalog=catalog), patch.object(knowledge.Path, "read_text",
                    return_value=json.dumps(catalog)), self.assertRaises(ServiceError):
                knowledge.load_catalog()
        for error in (OSError("private path"), UnicodeDecodeError("utf8", b"x", 0, 1, "bad")):
            with patch.object(knowledge.Path, "read_text", side_effect=error), self.assertRaises(ServiceError):
                knowledge.load_catalog()

    def test_random_choice_never_repeats_until_current_pool_is_exhausted(self):
        previous = None
        with patch.object(knowledge.random, "choice", side_effect=lambda pool: pool[-1]) as choose:
            first = self.select(previous)
            second = self.select(first)
            third = self.select(second)
        self.assertEqual(first["sections"]["medical"]["id"], "medical-b")
        self.assertEqual(second["sections"]["medical"]["id"], "medical-a")
        self.assertEqual(third["sections"]["medical"]["id"], "medical-b")
        self.assertNotEqual(first["sections"]["seasonal"]["id"], second["sections"]["seasonal"]["id"])
        self.assertEqual(first["sections"]["history"], self.entries[-1])
        self.assertEqual(len(choose.call_args_list[0].args[0]), 2)
        self.assertEqual(len(choose.call_args_list[3].args[0]), 1)
        self.assertEqual(first["rotation"]["medical"], ["medical-b"], "Selection must not mutate prior snapshots")

    def test_seasonal_reset_preserves_other_seasons_and_catalog_changes_do_not_reset_history(self):
        previous = {"rotation": {"seasonal": ["winter", "autumn-a", "autumn-b", "removed"]}}
        first = self.select(previous)
        self.assertIn("winter", first["rotation"]["seasonal"])
        self.assertIn("removed", first["rotation"]["seasonal"])
        self.assertEqual(len(set(first["rotation"]["seasonal"]) & {"autumn-a", "autumn-b"}), 1)
        self.entries.append(self.entry("new", "seasonal", months=[10]))
        with patch.object(knowledge.random, "choice", side_effect=lambda pool: pool[-1]):
            second = self.select(first)
        self.assertEqual(second["sections"]["seasonal"]["id"], "new")
        self.entries[:] = [entry for entry in self.entries if entry["id"] not in ("new", "winter")]
        third = self.select(second)
        self.assertIn("new", third["rotation"]["seasonal"])
        self.assertNotEqual(third["sections"]["seasonal"]["id"], first["sections"]["seasonal"]["id"])

    def test_cross_year_week_uses_both_months_and_exact_prior_year_anniversaries(self):
        self.week = (2026, 53, date(2026, 12, 27), date(2027, 1, 2))
        self.entries[:] = [self.entry("december", "seasonal", months=[12]),
                           self.entry("january", "seasonal", months=[1])]
        for event, valid in (("1900-12-27", True), ("1900-01-02", True), ("2026-01-01", True),
                             ("2026-12-27", False), ("2027-01-01", False), ("1900-01-03", False)):
            self.entries[:] = self.entries[:2] + [self.entry("event", "history", event_date=event)]
            with self.subTest(event=event), patch.object(knowledge.random, "choice",
                    side_effect=lambda pool: pool[-1]) as choose:
                selected = self.select()
                self.assertEqual("history" in selected["sections"], valid)
                self.assertEqual({item["id"] for item in choose.call_args_list[0].args[0]},
                                 {"december", "january"})

    def test_leap_anniversary_requires_actual_february_29_and_empty_pools_stay_empty(self):
        self.entries[:] = [self.entry("leap", "history", event_date="2000-02-29")]
        for year, valid in ((2026, False), (2028, True)):
            self.week = (year, 9, date(year, 2, 25), date(year, 3, 3))
            self.assertEqual("history" in self.select()["sections"], valid)
        self.entries.clear()
        selected = self.select({"rotation": {"medical": ["removed"]}})
        self.assertEqual(selected["sections"], {})
        self.assertEqual(selected["rotation"]["medical"], ["removed"])


class WeeklyKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.week = (2026, 40, date(2026, 10, 4), date(2026, 10, 10))
        self.inputs = {"stories": [{"headline": "Saved headline"}],
                       "editorial_dictionaries": {"terms": ["saved terminology"]},
                       "knowledge": {"sources": None, "captures": {}, "sections": None}}
        self.sources = {kind: [f"https://who.int/{kind}"] for kind in knowledge.KINDS}
        self.quotes = {
            "medical": "The source documents 37 cases in the medical evidence.",
            "seasonal": "Official seasonal guidance recommends washing hands regularly.",
            "history": "The public health institution opened on 5 October 1900.",
        }
        self.result = {kind: {"source": 0, "body": quote, "quote": quote,
                              "event_date": "1900-10-05" if kind == "history" else None}
                       for kind, quote in self.quotes.items()}
        self.saved = []
        self.model_patch = patch.object(knowledge, "model_json", side_effect=[self.sources, self.result])
        self.model = self.model_patch.start()
        self.addCleanup(self.model_patch.stop)
        self.render_patch = patch.object(knowledge, "render_page", side_effect=self.page)
        self.render = self.render_patch.start()
        self.addCleanup(self.render_patch.stop)
        client = patch.object(knowledge.httpx, "Client")
        client.start()
        self.addCleanup(client.stop)

    def page(self, client, url, mode):
        self.assertEqual(mode, "article")
        self.assertEqual(self.saved[-1]["sources"], self.sources,
                         "Candidate URLs must persist before acquisition")
        kind = url.rsplit("/", 1)[-1]
        return {"url": url + "/canonical", "title": kind + " source", "text": self.quotes[kind]}

    def persist(self):
        self.saved.append(deepcopy(self.inputs["knowledge"]))

    def prepare(self):
        return knowledge.prepare(self.inputs, self.week, self.persist)

    def test_sources_and_each_capture_persist_before_grounded_summary_and_result_is_reused(self):
        def model(instruction, context):
            if "evidence" not in context:
                self.assertEqual(context["themes"], ["Saved headline"])
                self.assertEqual(context["week_start"], "2026-10-04")
                return self.sources
            self.assertEqual(context["evidence"], self.saved[-1]["captures"])
            self.assertEqual(set(context["evidence"]), set(knowledge.KINDS))
            self.assertEqual(context["editorial_dictionaries"], self.inputs["editorial_dictionaries"])
            return self.result

        self.model.side_effect = model
        sections = self.prepare()
        self.assertEqual([len(s["captures"]) for s in self.saved], [0, 1, 2, 3, 3])
        self.assertEqual(self.saved[-1]["sections"], sections)
        for kind in knowledge.KINDS:
            capture = self.saved[-1]["captures"][kind][0]
            self.assertIsNotNone(datetime.fromisoformat(capture["captured_at"]).tzinfo)
            self.assertEqual(sections[kind], {"body": self.result[kind]["body"],
                "quote": self.quotes[kind], "event_date": self.result[kind]["event_date"],
                "source_url": capture["url"], "source_title": capture["title"]})
        self.model.reset_mock(side_effect=True)
        self.render.reset_mock(side_effect=True)
        self.assertEqual(self.prepare(), sections)
        self.model.assert_not_called()
        self.render.assert_not_called()
        self.assertEqual(len(self.saved), 5)

    def test_acquisition_failure_keeps_successful_capture_and_retry_fetches_only_missing_kinds(self):
        def render(client, url, mode):
            if url.endswith("seasonal"):
                raise ServiceError("Unavailable")
            return self.page(client, url, mode)

        self.render.side_effect = render
        with self.assertRaisesRegex(ServiceError, "seasonal source"):
            self.prepare()
        captured = deepcopy(self.inputs["knowledge"]["captures"]["medical"])
        self.assertEqual(set(self.saved[-1]["captures"]), {"medical"})
        self.assertIsNone(self.saved[-1]["sections"])
        self.assertEqual(self.model.call_count, 1)
        self.assertIsNone(self.inputs["knowledge"]["sources"])
        self.assertEqual(self.inputs["knowledge"]["unavailable_sources"], self.sources["seasonal"])
        self.sources["seasonal"] = ["https://who.int/replacement/seasonal"]
        self.model.side_effect = [self.sources, self.result]
        self.render.reset_mock()
        self.render.side_effect = self.page
        self.prepare()
        self.assertEqual([call.args[1] for call in self.render.call_args_list],
                         [self.sources[kind][0] for kind in ("seasonal", "history")])
        self.assertEqual(self.inputs["knowledge"]["captures"]["medical"], captured)

    def test_failed_candidate_uses_next_frozen_url(self):
        self.sources["medical"].insert(0, "https://who.int/unavailable")

        def render(client, url, mode):
            if url.endswith("unavailable"):
                raise ServiceError("Unavailable")
            return self.page(client, url, mode)

        self.render.side_effect = render
        self.assertEqual(self.prepare()["medical"]["source_url"], "https://who.int/medical/canonical")
        self.assertEqual(self.render.call_count, 4)

    def test_provider_failure_retries_summary_using_saved_evidence_without_discovery_or_fetch(self):
        self.model.side_effect = [self.sources, ServiceError("Provider unavailable"), self.result]
        with self.assertRaisesRegex(ServiceError, "Provider unavailable"):
            self.prepare()
        frozen = deepcopy(self.saved[-1])
        self.assertEqual(set(frozen["captures"]), set(knowledge.KINDS))
        self.assertIsNone(frozen["sections"])
        self.render.reset_mock()
        self.prepare()
        self.render.assert_not_called()
        self.assertEqual(self.model.call_count, 3)
        self.assertEqual(self.model.call_args.args[1]["evidence"], frozen["captures"])

    def test_invalid_candidate_urls_never_fetch_or_persist(self):
        for urls in ([], ["http://who.int/a"], ["not a URL"], "https://who.int/a",
                     ["https://who.int/a"] * 3):
            with self.subTest(urls=urls):
                self.model.side_effect = None
                self.model.return_value = {**self.sources, "medical": urls}
                with self.assertRaises(ServiceError):
                    self.prepare()
                self.assertEqual(self.saved, [])
                self.render.assert_not_called()

    def test_ungrounded_copy_rejected_without_losing_captures_then_corrected_retry_succeeds(self):
        for kind, change in (
            ("medical", {"quote": "An invented supporting quote never copied from the captured source."}),
            ("medical", {"source": 1}), ("medical", {"source": -1}),
            ("medical", {"source": 2}), ("medical", {"source": "0"}),
            ("medical", {"source": True}), ("medical", {"body": "There were 999 cases."}),
            ("medical", {"event_date": "1900-10-05"}),
            ("history", {"event_date": None}), ("history", {"event_date": "1900-10-11"}),
            ("history", {"event_date": "2026-10-05"}), ("history", {"event_date": "2027-10-05"}),
            ("history", {"event_date": "1901-10-05"}),
            ("history", {"event_date": "1900-02-30"}),
        ):
            with self.subTest(kind=kind, change=change):
                self.inputs["knowledge"] = {"sources": None, "captures": {}, "sections": None}
                self.saved.clear()
                invalid = deepcopy(self.result)
                invalid[kind].update(change)
                self.model.side_effect = [self.sources, invalid, self.result]
                with self.assertRaisesRegex(ServiceError, "not grounded"):
                    self.prepare()
                self.assertIsNone(self.saved[-1]["sections"])
                self.assertEqual(set(self.saved[-1]["captures"]), set(knowledge.KINDS) - {kind})
                self.render.reset_mock()
                self.sources[kind] = [self.sources[kind][0] + "/" + kind]
                self.model.side_effect = [self.sources, self.result]
                self.prepare()
                self.assertEqual(self.render.call_count, 1)

    def test_numeric_conventions_preserve_values_across_scripts_and_grouping(self):
        self.quotes["medical"] = "Medical evidence records ١٠٠٠٠ people and 18.5% of admissions."
        self.result["medical"].update(quote=self.quotes["medical"], body="10,000 شخص، بنسبة 18.5%.")
        self.assertEqual(self.prepare()["medical"]["body"], self.result["medical"]["body"])

    def test_numeric_grounding_requires_whole_tokens_including_percentages(self):
        self.quotes["medical"] = "The medical evidence records 1999 (١٩٩٩) cases and 18 (١٨) admissions."
        self.result["medical"]["quote"] = self.quotes["medical"]
        for body, valid in (("1999 cases and 18 admissions.", True),
                            ("١٩٩٩ cases and ١٨ admissions.", True),
                            ("999 cases.", False), ("٩٩٩ cases.", False),
                            ("18% admissions.", False), ("١٨٪ admissions.", False)):
            with self.subTest(body=body):
                self.inputs["knowledge"] = {"sources": None, "captures": {}, "sections": None}
                self.saved.clear()
                self.result["medical"]["body"] = body
                self.model.side_effect = [self.sources, self.result]
                if valid:
                    self.assertEqual(self.prepare()["medical"]["body"], body)
                else:
                    with self.assertRaisesRegex(ServiceError, "not grounded"):
                        self.prepare()
                    self.assertIsNone(self.saved[-1]["sections"])

    def test_history_anniversary_across_year_boundary_uses_each_reporting_day_year(self):
        self.week = (2026, 53, date(2026, 12, 27), date(2027, 1, 2))
        for event, valid in (("1900-12-27", True), ("1900-01-02", True),
                             ("2026-01-01", True), ("2026-12-27", False),
                             ("2027-01-01", False), ("1900-01-03", False)):
            with self.subTest(event=event):
                self.inputs["knowledge"] = {"sources": None, "captures": {}, "sections": None}
                self.quotes["history"] = f"The documented public health event occurred on {event}."
                self.result["history"].update(body=self.quotes["history"], quote=self.quotes["history"], event_date=event)
                self.model.side_effect = [self.sources, self.result]
                if valid:
                    self.assertEqual(self.prepare()["history"]["event_date"], event)
                else:
                    with self.assertRaisesRegex(ServiceError, "not grounded"):
                        self.prepare()

    def test_complete_event_date_must_be_in_quote_not_just_elsewhere_on_page(self):
        self.result["history"]["quote"] = "The public health institution opened to serve the community."
        self.quotes["history"] += " " + self.result["history"]["quote"]
        with self.assertRaisesRegex(ServiceError, "not grounded"):
            self.prepare()

    def test_date_quote_formats_require_full_date(self):
        for quote in ("5 October 1900", "October 5, 1900", "5 Oct 1900", "1900-10-05", "٥ أكتوبر ١٩٠٠"):
            with self.subTest(quote=quote):
                self.assertTrue(knowledge.date_in_quote(date(1900, 10, 5), quote))
        for quote in ("5 October", "October 1900", "15 October 1900", "5 October 19001", "1900-10-15"):
            with self.subTest(quote=quote):
                self.assertFalse(knowledge.date_in_quote(date(1900, 10, 5), quote))


class KnowledgeProviderTests(unittest.TestCase):
    def test_provider_protocol_and_invalid_responses(self):
        real_client = httpx.Client
        payload = {kind: ["https://who.int/source"] for kind in knowledge.KINDS}
        response = {"choices": [{"message": {"content": json.dumps(payload)}}]}

        def respond(request):
            self.assertEqual(str(request.url), "https://model.test/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer fixture")
            sent = json.loads(request.content)
            self.assertEqual(sent["response_format"], {"type": "json_object"})
            self.assertEqual(json.loads(sent["messages"][1]["content"]), {"week": "saved"})
            return httpx.Response(200, json=response)

        with patch.dict(os.environ, {"LLM_BASE_URL": "https://model.test/v1/", "LLM_API_KEY": "fixture",
                                     "LLM_MODEL": "fixture"}), patch.object(knowledge.httpx, "Client",
                side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(respond), **kwargs)):
            self.assertEqual(knowledge.model_json("instruction", {"week": "saved"}), payload)
            for invalid in ({}, {"medical": []}, [], None):
                response = {"choices": [{"message": {"content": json.dumps(invalid)}}]}
                with self.subTest(invalid=invalid), self.assertRaises(ServiceError):
                    knowledge.model_json("instruction", {"week": "saved"})
            response = {"choices": []}
            with self.assertRaises(ServiceError):
                knowledge.model_json("instruction", {"week": "saved"})
