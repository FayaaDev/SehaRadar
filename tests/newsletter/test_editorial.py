"""Shared weekly editorial copy; run inside the isolated physical-smoke backend."""

import json
import os
import unittest
from unittest.mock import patch

import httpx

from newsletter import digest, editorial
from newsletter.services import ServiceError


class EditorialTests(unittest.TestCase):
    def test_editable_dictionaries_are_fresh_json_values(self):
        first = editorial.load_dictionaries()
        self.assertEqual(json.loads(json.dumps(first)), first)
        self.assertEqual(first["medical"]["terms"]["WHO"], "منظمة الصحة العالمية")
        self.assertEqual(first["medical"]["terms"]["CDC"], "مراكز مكافحة الأمراض والوقاية منها")
        first["medical"]["terms"]["WHO"] = "تعديل"
        self.assertEqual(editorial.standardize_text("WHO", first), "تعديل")
        self.assertEqual(editorial.standardize_text("WHO"), "منظمة الصحة العالمية")
        self.assertEqual(editorial.standardize_text("WHO ١٢٣٤ حالات", {}), "WHO ١٢٣٤ حالات")

    def test_actual_weekly_abbreviations_and_token_boundaries(self):
        terms = editorial.load_dictionaries()["medical"]["terms"]
        for abbreviation in ("WHO", "CDC", "ECDC", "NHS England", "NHS", "A&E",
                             "CIDRAP", "JAMA", "FDA", "GLP-1", "RSV", "MMWR"):
            with self.subTest(abbreviation=abbreviation):
                self.assertEqual(editorial.standardize_text(f"({abbreviation})"), f"({terms[abbreviation]})")
        self.assertEqual(editorial.standardize_text("مراكز CDC"), terms["CDC"])
        unchanged = "WHOLE CDC123 X-CDC CDC-X who VAX-31 OPUS-1 PCV20 PCV21"
        self.assertEqual(editorial.standardize_text(unchanged), unchanged)
        plain = editorial.standardize_text("<WHO & CDC>")
        self.assertEqual(plain, "<" + terms["WHO"] + " & " + terms["CDC"] + ">")

    def test_actual_weekly_quantity_formats(self):
        cases = {
            "8034 حالات": "8,034 حالات",
            "1715 إصابة": "1,715 إصابة",
            "200 000 شخص": "200,000 شخص",
            "22 800 حالة": "22,800 حالة",
            "٣٥٧٢ بالغاً": "3,572 بالغاً",
            "۱۲۳۴۵ جرعة": "12,345 جرعة",
            "١٬٢٢٢ إصابة": "1,222 إصابة",
            "1\u00a0234\u00a0567 cases": "1,234,567 cases",
            "1\u202f234 deaths": "1,234 deaths",
            "2026 حالة": "2,026 حالة",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                result = editorial.standardize_text(source)
                self.assertEqual(result, expected)
                self.assertEqual(editorial.standardize_text(result), result)

    def test_decimals_dates_identifiers_and_ambiguous_numbers_are_preserved(self):
        for text in ("2026", "عام 2026", "17 أكتوبر 2026", "2026-10-17", "17/10/2026",
                     "2026-10-17T12:03:22.512553+00:00", "12345", "رقم 12345 حالة",
                     "ID: 12345 cases", "ID 123 456 cases", "رقم 2025-2024", "NCT12345678",
                     "ISBN 978-1234567890", "VAX-31", "OPUS-2", "PCV20", "007123 cases",
                     "7.3 مليون", "76.10%", "1234.50 cases", "1234,50 cases",
                     "1.234,50 cases", "1234/5678 cases", "1234-5678 cases",
                     "-12345 cases", "+12345 cases", "1234:5678 cases",
                     "17 / 10 / 2026 cases", "1234 - 5678 cases"):
            with self.subTest(text=text):
                self.assertEqual(editorial.standardize_text(text), text)
        self.assertEqual(editorial.standardize_text("١٨٫٥٠٪ في ٢٠٢٦-١٠-١٧"), "18٫50٪ في 2026-10-17")

    def test_year_ranges_are_chronological_and_ltr_isolated_once(self):
        for text in ("2025-2024", "٢٠٢٤ – ٢٠٢٥", "2024-2025"):
            with self.subTest(text=text):
                result = editorial.standardize_text("خلال " + text + " فقط")
                self.assertEqual(result, "خلال \u20662024-2025\u2069 فقط")
                self.assertEqual(editorial.standardize_text(result), result)
        for identifier in ("ID 2025-2024", "ABC-2025-2024", "2024-2025-01", "2024/2025"):
            self.assertEqual(editorial.standardize_text(identifier), identifier)

    def test_actual_model_prompt_uses_supplied_snapshot_and_keeps_grounding(self):
        dictionaries = editorial.load_dictionaries()
        dictionaries["medical"]["terms"]["WHO"] = "ترجمة محررة 999"
        story = {"id": 7, "topic": "صحة", "headline": "WHO", "body": "8034 حالات و٣٧ وفاة"}
        output = {"intro": "8,034 حالات و37 وفاة", "top_story_ids": [7],
                  "number": {"story_id": 7, "figure": "8034", "caption": "8,034 حالات"}}
        requests = []
        real_client = httpx.Client

        def respond(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(output)}}]})

        with patch.dict(os.environ, {"LLM_BASE_URL": "http://model.test/v1", "LLM_API_KEY": "fixture",
                                     "LLM_MODEL": "fixture"}), \
                patch.object(digest.httpx, "Client", side_effect=lambda **kw: real_client(
                    transport=httpx.MockTransport(respond), **kw)), \
                patch.object(digest, "load_dictionaries", side_effect=AssertionError("Use frozen snapshot")):
            self.assertEqual(digest.generate_digest([story], {}, dictionaries).intro, output["intro"])
            context = json.loads(requests[0]["messages"][1]["content"])
            self.assertEqual(context["editorial_dictionaries"], dictionaries)
            self.assertEqual(context["stories"][0]["body"], story["body"])
            self.assertIn("Exact-copy figure fields", requests[0]["messages"][0]["content"])
            for change in ({"intro": "8,035 حالات"}, {"intro": "999 حالة"},
                           {"number": {"story_id": 7, "figure": "8,034", "caption": "عدد الحالات"}}):
                with self.subTest(change=change):
                    output.update(change)
                    with self.assertRaises(ServiceError):
                        digest.generate_digest([story], {}, dictionaries)
                    output["intro"] = "8,034 حالات و37 وفاة"


if __name__ == "__main__":
    unittest.main()
