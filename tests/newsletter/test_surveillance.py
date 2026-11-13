"""Offline extraction contracts and deterministic outbreak arithmetic."""

import json
import os
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import httpx

from newsletter import surveillance
from newsletter.services import ServiceError

REAL_CLIENT = httpx.Client
START, END = "2026-01-01", "2026-02-28"


def observation(story_id=1, count=10, start="2026-01-01", end="2026-01-07", **changes):
    return {"story_id": story_id, "place": "السودان", "disease": "الكوليرا",
            "scope": "national", "region": None, "metric": "cases", "category": "confirmed",
            "case_definition": "حالات مؤكدة", "definition_evidence": "حالات مؤكدة",
            "qualifier": "observed", "count": count, "evidence": f"رُصدت {count:,} حالات مؤكدة.",
            "kind": "interval", "period_start": start, "period_end": end,
            "period_evidence": f"من {start} إلى {end}" if start and end else None, **changes}


def story(item, report="2026-02-01", **changes):
    return {"id": item["story_id"], "headline": "تقرير الكوليرا",
            "body": item["evidence"] + "\n" + (item["period_evidence"] or ""),
            "news_date": report, "source_url": f'https://source.test/{item["story_id"]}', **changes}


class SurveillanceTests(unittest.TestCase):
    def prepare(self, observations, stories=None, output=None, previous=None, dictionaries=None, end=END):
        stories = stories if stories is not None else [story(item) for item in observations]
        calls = []

        def respond(request):
            payload = json.loads(json.loads(request.content)["messages"][1]["content"])
            calls.append(payload)
            ids = {item["id"] for item in payload["stories"]}
            result = {"observations": [item for item in observations if item["story_id"] in ids]}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(
                output if output is not None else result)}}]})

        with patch.dict(os.environ, {"LLM_BASE_URL": "https://model.test/v1", "LLM_API_KEY": "fixture",
                                     "LLM_MODEL": "fixture"}), patch.object(
                surveillance.httpx, "Client", side_effect=lambda **kwargs: REAL_CLIENT(
                    transport=httpx.MockTransport(respond), **kwargs)), patch.object(
                surveillance, "llm_configured", return_value=True):
            result = surveillance.prepare(stories, START, end, dictionaries or {}, previous=previous)
        return result, calls

    def test_disjoint_equal_counts_sum_but_duplicate_interval_does_not(self):
        items = [observation(), observation(2), observation(3, start="2026-01-08", end="2026-01-14")]
        result, _ = self.prepare(items)
        self.assertEqual(len(result["rows"]), 1)
        self.assertTrue(result["rows"][0]["figure"].startswith("20 حالة"))
        self.assertIn("2026-01-08", result["rows"][0]["note"])
        self.assertEqual(len(result["observations"]), 3)
        json.dumps(result)

    def test_new_cumulative_supersedes_and_correction_can_decrease(self):
        items = [observation(1, count=100),
                 observation(2, count=150, end="2026-01-14", kind="cumulative"),
                 observation(3, count=120, end="2026-01-14", kind="cumulative")]
        stories = [story(item, report=f"2026-01-{15 + index:02}") for index, item in enumerate(items)]
        result, _ = self.prepare(items, stories)
        self.assertTrue(result["rows"][0]["figure"].startswith("120 حالة"))
        self.assertNotIn("370", result["rows"][0]["figure"])

    def test_cumulative_plus_disjoint_incidence_is_additive(self):
        items = [observation(1, count=100, kind="cumulative"),
                 observation(2, count=10, start="2026-01-08", end="2026-01-14")]
        result, _ = self.prepare(items)
        self.assertTrue(result["rows"][0]["figure"].startswith("110 حالات"))

    def test_partial_overlap_reports_latest_not_sum(self):
        items = [observation(1, count=100, end="2026-01-10", kind="cumulative"),
                 observation(2, count=40, start="2026-01-08", end="2026-01-14")]
        result, _ = self.prepare(items, [story(items[0], "2026-01-11"), story(items[1], "2026-01-15")])
        figure = result["rows"][0]["figure"]
        self.assertIn("لا يتوافر مجموع موثوق", figure)
        self.assertIn("آخر تقرير فقط: 40 حالة", figure)
        self.assertNotIn("140", figure)

    def test_same_day_conflicts_do_not_choose_arbitrary_total(self):
        items = [observation(1, count=100), observation(2, count=90)]
        result, _ = self.prepare(items)
        self.assertIn("تقارير متعارضة", result["rows"][0]["figure"])
        self.assertNotIn("190", result["rows"][0]["figure"])

    def test_newer_weekly_subset_does_not_replace_cumulative(self):
        items = [observation(1, count=100, end="2026-01-14", kind="cumulative"),
                 observation(2, count=10, start="2026-01-08", end="2026-01-14")]
        result, _ = self.prepare(items, [story(items[0], "2026-01-15"), story(items[1], "2026-01-16")])
        self.assertIn("آخر تقرير فقط: 10 حالات", result["rows"][0]["figure"])
        self.assertNotIn("110", result["rows"][0]["figure"])

    def test_unknown_periods_never_add_across_article_weeks(self):
        items = [observation(1, start=None, end=None), observation(2, count=20, start=None, end=None)]
        result, _ = self.prepare(items, [story(items[0], "2026-01-07"), story(items[1], "2026-01-14")])
        self.assertIn("آخر تقرير فقط: 20 حالة", result["rows"][0]["figure"])
        self.assertIn("الفترة غير محددة", result["rows"][0]["note"])
        self.assertNotIn("30 حالة", result["rows"][0]["figure"])

    def test_invented_disjoint_periods_with_real_unrelated_quote_cannot_be_summed(self):
        items = [observation(1, period_evidence="خلال فترة سابقة"),
                 observation(2, count=20, start="2026-01-08", end="2026-01-14",
                             period_evidence="خلال فترة سابقة")]
        result, _ = self.prepare(items, [story(items[0], "2026-01-15"), story(items[1], "2026-01-22")])
        self.assertNotIn("30 حالة", result["rows"][0]["figure"])
        self.assertIn("آخر تقرير فقط: 20 حالة", result["rows"][0]["figure"])
        self.assertIn("الفترة غير محددة", result["rows"][0]["note"])
        for item in result["observations"]:
            self.assertIsNone(item["period_start"])
            self.assertIsNone(item["period_end"])
            self.assertIsNone(item["period_evidence"])

    def test_explicit_quote_dates_support_iso_arabic_digits_and_full_month_names(self):
        for quote in ("من 2026-01-01 إلى 2026-01-07",
                      "من ٢٠٢٦-٠١-٠١ إلى ٢٠٢٦-٠١-٠٧",
                      "من ١ يناير ٢٠٢٦ إلى ٧ يناير ٢٠٢٦",
                      "From 1 January 2026 to 7 January 2026"):
            with self.subTest(quote=quote):
                result, _ = self.prepare([observation(period_evidence=quote)])
                saved = result["observations"][0]
                self.assertEqual(saved["period_start"], "2026-01-01")
                self.assertEqual(saved["period_end"], "2026-01-07")
                self.assertEqual(saved["period_evidence"], quote)

    def test_unverified_or_mismatched_date_boundaries_become_unknown(self):
        for quote in ("من 1 إلى 7 يناير 2026", "من 2026-01-02 إلى 2026-01-07",
                      "سابقا، وحتى 2026-01-07", "من 31 فبراير 2026 إلى 7 يناير 2026"):
            with self.subTest(quote=quote):
                result, _ = self.prepare([observation(period_evidence=quote)])
                self.assertIsNone(result["observations"][0]["period_start"])
                self.assertIsNone(result["observations"][0]["period_end"])
                self.assertIn("آخر تقرير فقط", result["rows"][0]["figure"])

    def test_national_regions_metrics_definitions_estimates_stay_separate(self):
        items = [observation(1, count=100),
                 observation(2, count=20, scope="regional", region="الخرطوم"),
                 observation(3, count=3, metric="deaths"),
                 observation(4, count=30, category="suspected", case_definition="حالات مشتبه بها"),
                 observation(5, count=40, qualifier="estimate")]
        result, _ = self.prepare(items)
        self.assertEqual(len(result["rows"]), 1)
        figure = result["rows"][0]["figure"]
        self.assertEqual(len(figure.splitlines()), 5)
        for value in ("100 حالة", "20 حالة", "3 وفيات", "مشتبه بها", "تقديري", "إقليمي: الخرطوم"):
            self.assertIn(value, figure)
        self.assertNotIn("193", figure)

    def test_regional_only_not_presented_as_national(self):
        items = [observation(1, scope="regional", region="الخرطوم"),
                 observation(2, scope="regional", region="كسلا")]
        result, _ = self.prepare(items)
        self.assertIn("الخرطوم", result["rows"][0]["figure"])
        self.assertIn("كسلا", result["rows"][0]["figure"])
        self.assertNotIn("وطني", result["rows"][0]["figure"])
        self.assertNotIn("20 حالة", result["rows"][0]["figure"])

    def test_missing_definition_prevents_sum_of_disjoint_intervals(self):
        items = [observation(1, case_definition=None, definition_evidence=None),
                 observation(2, case_definition=None, definition_evidence=None,
                             start="2026-01-08", end="2026-01-14")]
        result, _ = self.prepare(items)
        self.assertIn("لا يتوافر مجموع موثوق", result["rows"][0]["figure"])
        self.assertNotIn("20 حالة", result["rows"][0]["figure"])

    def test_unknown_definition_cannot_assert_cumulative_supersession(self):
        items = [observation(1, count=100, case_definition=None, definition_evidence=None),
                 observation(2, count=90, case_definition=None, definition_evidence=None,
                             end="2026-01-14", kind="cumulative")]
        result, _ = self.prepare(items, [story(items[0], "2026-01-08"), story(items[1], "2026-01-15")])
        self.assertIn("لا يتوافر مجموع موثوق", result["rows"][0]["figure"])
        self.assertIn("آخر تقرير فقط: 90 حالة", result["rows"][0]["figure"])

    def test_repeated_report_does_not_hide_latest_date_during_overlap(self):
        items = [observation(1), observation(2),
                 observation(3, count=20, start="2026-01-05", end="2026-01-10")]
        stories = [story(items[0], "2026-01-08"), story(items[1], "2026-01-20"),
                   story(items[2], "2026-01-11")]
        result, _ = self.prepare(items, stories)
        self.assertIn("آخر تقرير فقط: 10 حالات", result["rows"][0]["figure"])
        self.assertIn("2026-01-20", result["rows"][0]["note"])

    def test_duplicate_unknown_period_quotes_from_same_source_are_not_summed(self):
        first = observation(start=None, end=None)
        second = {**first, "evidence": "10 حالات مؤكدة"}
        result, _ = self.prepare([first, second], [story(first)])
        self.assertIn("آخر تقرير فقط: 10 حالات", result["rows"][0]["figure"])
        self.assertNotIn("20 حالة", result["rows"][0]["figure"])

    def test_zero_is_only_shown_when_explicitly_reported(self):
        result, _ = self.prepare([observation(count=0)])
        self.assertTrue(result["rows"][0]["figure"].startswith("0 حالة"))
        empty, _ = self.prepare([])
        self.assertEqual(empty["status"], "no_verified_numbers")
        self.assertIn("لا تتوافر أعداد موثقة", surveillance.render(empty))
        self.assertNotIn("0 حالة", surveillance.render(empty))

    def test_all_batches_have_names_and_frozen_report_dates(self):
        items = [observation(i) for i in range(1, 82)]
        result, calls = self.prepare(items)
        self.assertEqual([len(call["stories"]) for call in calls], [40, 40, 1])
        self.assertEqual(len(result["observations"]), 81)
        self.assertEqual(calls[0]["previous_names"], [])
        self.assertEqual(calls[1]["previous_names"][0]["place"], "السودان")
        self.assertEqual(calls[2]["stories"][0]["report_date"], "2026-02-01")

    def test_unchanged_history_and_negative_results_are_not_reextracted(self):
        old = observation()
        frozen = [story(old), story(observation(2), body="لا توجد أعداد في هذا الخبر.")]
        previous, _ = self.prepare([old], frozen)
        previous["stories"] = frozen
        new = observation(3, count=20, start="2026-01-08", end="2026-01-14")
        result, calls = self.prepare([new], frozen + [story(new)], previous=previous)
        self.assertEqual([[item["id"] for item in call["stories"]] for call in calls], [[3]])
        self.assertEqual([item["story_id"] for item in result["observations"]], [1, 3])
        self.assertTrue(result["rows"][0]["figure"].startswith("30 حالة"))
        self.assertEqual(calls[0]["previous_names"][0]["disease"], "الكوليرا")
        result["stories"] = frozen + [story(new)]
        replay, calls = self.prepare([], result["stories"], previous=result)
        self.assertEqual(calls, [])
        self.assertEqual(replay["rows"], result["rows"])

    def test_changed_or_removed_story_does_not_reuse_old_observations(self):
        original = observation()
        frozen = story(original)
        previous, _ = self.prepare([original], [frozen])
        previous["stories"] = [frozen]
        for changes in ({"id": 2}, {"headline": "عنوان جديد"}, {"body": "نص بلا أعداد"},
                        {"news_date": "2026-02-02"}, {"source_published_at": "2026-02-01"},
                        {"source_url": "https://source.test/revised"}, {"source_title": "مرجع آخر"}):
            with self.subTest(changes=changes):
                changed = {**frozen, **changes}
                result, calls = self.prepare([], [changed], previous=previous)
                self.assertEqual(len(calls), 1)
                self.assertEqual(result["observations"], [])
        result, calls = self.prepare([], [], previous=previous)
        self.assertEqual(result["observations"], [])
        self.assertEqual(calls, [])

    def test_unknown_cache_policy_or_unavailable_result_forces_fresh_extraction(self):
        item = observation()
        previous, _ = self.prepare([item])
        previous["stories"] = [story(item)]
        for changes in ({"policy": "unknown"}, {"policy": "outbreak-observations-v1"},
                        {"policy": "outbreak-observations-v2"},
                        {"policy": None}, {"status": "unavailable"}):
            with self.subTest(changes=changes):
                result, calls = self.prepare([item], previous={**previous, **changes})
                self.assertEqual(len(calls), 1)
                self.assertEqual(len(result["observations"]), 1)
        result, calls = self.prepare([item], previous=previous, dictionaries={"medical": {"terms": {}}})
        self.assertEqual(len(calls), 1)
        self.assertNotEqual(result["dictionary_fingerprint"], previous["dictionary_fingerprint"])

    def test_matching_policy_requires_valid_saved_evidence_and_input(self):
        item = observation()
        previous, _ = self.prepare([item])
        previous["stories"] = [story(item)]
        for changes in ({"stories": []}, {"observations": None}, {"observations": ["bad"]},
                        {"observations": [{**previous["observations"][0], "count": 99}]},
                        {"observations": [{**previous["observations"][0], "report_date": "2026-02-02"}]}):
            with self.subTest(changes=changes), self.assertRaises(ServiceError):
                self.prepare([item], previous={**previous, **changes})

    def test_period_can_precede_first_newsletter(self):
        result, _ = self.prepare([observation(start="2025-12-01", kind="cumulative")])
        self.assertIn("2025-12-01", result["rows"][0]["note"])
        self.assertIn("قد تسبق بداية النشرة", surveillance.render(result))

    def test_twenty_disjoint_weeks_keep_numeric_cell_compact_and_notes_complete(self):
        definition = "حالات مؤكدة مختبريا لدى الأطفال المسجلين في نظام الترصد بالمرافق الصحية"
        items = []
        for week in range(20):
            start = date(2026, 1, 1) + timedelta(weeks=week)
            end = start + timedelta(days=6)
            items.append(observation(week + 1, count=100, start=start.isoformat(), end=end.isoformat(),
                                     case_definition=definition, definition_evidence=definition,
                                     evidence=f"رُصدت 100 {definition}."))
        stories = [story(item, report=item["period_end"]) for item in items]
        result, _ = self.prepare(items, stories, end="2026-06-01")
        row = result["rows"][0]
        self.assertTrue(row["figure"].startswith("2,000 حالة"))
        self.assertLess(len(row["figure"]), 80)
        self.assertNotIn("2026-", row["figure"])
        self.assertNotIn(definition, row["figure"])
        markup = surveillance.render(result)
        table, notes = markup.split("</table>", 1)
        numeric_cell = table.rsplit("<td>", 1)[1].split("</td>", 1)[0]
        self.assertLess(len(numeric_cell), 80)
        self.assertIn(definition, notes)
        self.assertIn("تواريخ الأخبار", notes)
        self.assertNotIn("تواريخ التقارير", notes)
        self.assertIn("السودان — الكوليرا", notes)
        self.assertIn('href="#surveillance-source-1"', table)
        self.assertIn('id="surveillance-source-1"', notes)
        for item in items:
            self.assertIn(item["period_start"], notes)
            self.assertIn(item["period_end"], notes)
            self.assertIn(f'https://source.test/{item["story_id"]}', notes)

    def test_conflict_dates_and_full_definition_remain_in_associated_notes(self):
        items = [observation(1, count=100), observation(2, count=90)]
        result, _ = self.prepare(items)
        row = result["rows"][0]
        self.assertNotIn("2026-", row["figure"])
        markup = surveillance.render(result)
        notes = markup.split("</table>", 1)[1]
        for text in ("2026-01-01", "2026-01-07", "2026-02-01", "حالات مؤكدة", "تقارير متعارضة"):
            self.assertIn(text, notes)

    def test_missing_configuration_is_explicit_and_does_not_call_provider(self):
        with patch.object(surveillance, "llm_configured", return_value=False), \
                patch.object(surveillance.httpx, "Client") as client:
            result = surveillance.prepare([story(observation())], START, END, {})
        client.assert_not_called()
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["rows"], [])
        self.assertIn("لا تتوافر أعداد موثقة", surveillance.render(result))

    def test_malformed_provider_output_is_rejected(self):
        base = observation()
        for changes in ({"story_id": 999}, {"count": True}, {"count": "10"}, {"count": -10},
                        {"count": 10.0}, {"count": 11}, {"evidence": "اختلاق 10"},
                        {"period_start": "2026-01-08"}, {"period_end": "2026-02-02"},
                        {"period_end": "2026-02-30"}, {"period_start": "20260101"},
                        {"period_end": None}, {"period_evidence": "unsupported"},
                        {"definition_evidence": None}, {"definition_evidence": "unsupported"},
                        {"place": "Sudan"}, {"disease": "cholera"},
                        {"scope": "national", "region": "الخرطوم"},
                        {"scope": "regional", "region": None}, {"report_date": "2026-01-01"}):
            with self.subTest(changes=changes), self.assertRaises(ServiceError):
                self.prepare([base], output={"observations": [{**base, **changes}]})
        for output in ({}, {"observations": None}, {"observations": [], "other": "ignored?"}):
            with self.subTest(output=output), self.assertRaises(ServiceError):
                self.prepare([base], output=output)

    def test_numeric_fragments_and_signed_values_are_rejected(self):
        for evidence in ("رُصدت -10 حالات مؤكدة.", "رُصدت 10.5 حالات مؤكدة.",
                         "رُصدت 10% حالات مؤكدة.", "رُصدت x10 حالات مؤكدة.",
                         "رُصدت 10/100 حالات مؤكدة.", "رُصدت 10-20 حالات مؤكدة.",
                         "رُصدت >10 حالات مؤكدة."):
            item = observation(evidence=evidence)
            with self.subTest(evidence=evidence), self.assertRaises(ServiceError):
                self.prepare([item])

    def test_spaced_operators_percentages_ranges_and_scales_are_not_integer_counts(self):
        for expression in ("10 %", "10 ٪", "10 percent", "10 per cent", "10 في المئة",
                           "10 في المائة", "10 بالمئة", "10 بالمائة", "10 – 20", "10 — 20",
                           "10 - 20", "10 to 20", "between 10 and 20", "بين 10 و20",
                           "10 إلى 20", "10 الى 20", "> 10", "≥ 10", "- 10", "+ 10",
                           "more than 10", "at least 10", "أكثر من 10", "أقل من 10",
                           "10 على الأقل", "10 million", "10 thousand", "10 k",
                           "10 ملايين", "10 مليون", "10 ألف", "10 آلاف", "10 مليار"):
            item = observation(evidence=f"رُصدت {expression} حالات مؤكدة.")
            with self.subTest(expression=expression), self.assertRaises(ServiceError):
                self.prepare([item])

    def test_sentence_punctuation_and_unrelated_percentage_preserve_clear_case_count(self):
        for evidence in ("حالات مؤكدة. Cases: 10.", "حالات مؤكدة: 10.",
                         "حالات مؤكدة: 10. Positivity: 20 %.",
                         "Positivity: 10 %. Confirmed cases: 10. حالات مؤكدة.",
                         "حالات مؤكدة: 10. بلغت نسبة الإيجابية 10 في المئة.",
                         "حالات مؤكدة: ١٠. بلغت نسبة الإيجابية ٢٠ ٪."):
            with self.subTest(evidence=evidence):
                result, _ = self.prepare([observation(evidence=evidence)])
                self.assertEqual(result["observations"][0]["count"], 10)

    def test_invalid_frozen_input_is_not_silently_dropped(self):
        base = story(observation())
        for stories in ([base, base], [{**base, "news_date": None}],
                        [{**base, "news_date": "2026-03-01"}], [{**base, "body": None}]):
            with self.subTest(stories=stories), self.assertRaises(ServiceError):
                self.prepare([], stories=stories)

    def test_later_batch_failure_never_returns_partial_table(self):
        items = [observation(i) for i in range(1, 42)]
        items[-1]["count"] = -1
        with self.assertRaises(ServiceError):
            self.prepare(items)

    def test_provider_failure_does_not_leak_secrets_or_retry(self):
        with patch.object(surveillance, "llm_configured", return_value=True), patch.dict(os.environ, {
                "LLM_BASE_URL": "https://private.test/v1", "LLM_API_KEY": "secret", "LLM_MODEL": "fixture"}), \
                patch.object(surveillance.httpx, "Client") as client:
            client.return_value.__enter__.return_value.post.side_effect = httpx.ReadTimeout("secret")
            with self.assertRaises(ServiceError) as raised:
                surveillance.prepare([story(observation())], START, END, {})
        self.assertNotIn("secret", str(raised.exception))
        self.assertEqual(client.return_value.__enter__.return_value.post.call_count, 1)

    def test_truncated_but_parseable_provider_result_is_not_accepted(self):
        with patch.object(surveillance, "llm_configured", return_value=True), patch.dict(os.environ, {
                "LLM_BASE_URL": "https://model.test/v1", "LLM_API_KEY": "fixture", "LLM_MODEL": "fixture"}), \
                patch.object(surveillance.httpx, "Client") as client:
            response = client.return_value.__enter__.return_value.post.return_value
            response.json.return_value = {"choices": [{
                "finish_reason": "length", "message": {"content": '{"observations":[]}'}}]}
            with self.assertRaises(ServiceError):
                surveillance.prepare([story(observation())], START, END, {})

    def test_html_escapes_cells_and_only_links_safe_citations(self):
        result, _ = self.prepare([observation(count=1200)])
        row = result["rows"][0]
        row["place"] = "<script>country</script>"
        row["disease"] = '<img src=x onerror="bad">'
        row["figure"] += "\n<script>bad</script>"
        row["note"] += "\n<script>bad note</script>"
        row["sources"].append({"source_url": "javascript:alert(1)"})
        markup = surveillance.render({**result, "stories": [{"ignored": "metadata"}]})
        self.assertTrue(markup.startswith("<h2>رصد الأوبئة</h2>"))
        self.assertIn('<table class="epinews-surveillance">', markup)
        self.assertIn("<th>الدولة</th><th>المرض</th><th>العدد المجمع</th>", markup)
        self.assertIn("1,200 حالة", markup)
        self.assertIn("<br>", markup)
        self.assertNotIn("<script>", markup)
        self.assertNotIn("<img", markup)
        self.assertNotIn("javascript:", markup)
        self.assertIn('href="https://source.test/1"', markup)
        self.assertLess(markup.index("</table>"), markup.index('href="https://source.test/1"'))


if __name__ == "__main__":
    unittest.main()
