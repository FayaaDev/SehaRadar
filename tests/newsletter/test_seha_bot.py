"""Acquisition-contract regressions using the existing offline native plugin harness."""
import copy
import sqlite3
import unittest

import test_hermes_voting as harness


plugin = harness.plugin


class AcquisitionPluginTests(unittest.IsolatedAsyncioTestCase):
    setUp = harness.FastTrackTests.setUp
    rows = harness.FastTrackTests.rows
    ready = harness.FastTrackTests.ready
    restart = harness.FastTrackTests.restart
    tick = harness.FastTrackTests.tick

    async def intake(self):
        self.message.text = "#source https://example.org/one"
        await self.voting.source(self.update, self.context)
        await self.tick()
        return next(iter(self.items.values()))

    async def test_old_backend_shape_with_opt_in_on_post_and_get(self):
        item = await self.intake()
        self.assertEqual(plugin.source_result(copy.deepcopy(item)), item)
        self.restart()
        await self.tick()
        self.assertEqual([call[0] for call in self.calls], ["POST", "GET"])
        self.assertTrue(all("acquisition_version=1" in path for _, path, _ in self.calls))
        self.assertIn("message_id=17", self.calls[-1][1])
        self.assertEqual(self.bot.send_message.await_count, 1)

    async def test_optional_fields_validate_individually_and_as_extended_shape(self):
        item = await self.intake()
        fields = {"phase": "acquisition_retry", "failure_code": "browser_session",
                  "retry_at": "2026-10-20T10:00:00+00:00", "acquisition_attempts": 1}
        for key, value in fields.items():
            with self.subTest(key=key):
                self.assertEqual(plugin.source_result(dict(item, **{key: value}))[key], value)
        plugin.source_result(dict(item, **fields))
        for phase in plugin.SOURCE_PHASES:
            plugin.source_result(dict(item, phase=phase))
        for code in (*plugin.SOURCE_FAILURES, None):
            plugin.source_result(dict(item, failure_code=code))
        plugin.source_result(dict(item, retry_at=None, acquisition_attempts=0))
        plugin.source_result(dict(item, retry_at="2026-10-20T10:00:00Z"))

    async def test_new_backend_extended_intake_and_message_status(self):
        normal = self.request.side_effect

        async def extended(method, path, payload=None):
            result = await normal(method, path, payload)
            items = [result] if method == "POST" else result["items"]
            for item in items:
                item.update(phase="acquisition", failure_code=None, retry_at=None, acquisition_attempts=0)
            return result

        self.request.side_effect = extended
        await self.intake()
        self.assertEqual(self.rows("source_intake")[0]["state"], "accepted")
        self.assertEqual(self.bot.send_message.await_count, 2)  # Acceptance plus acquisition phase.
        self.restart()
        await self.tick()
        self.assertEqual(self.bot.send_message.await_count, 2)
        self.assertEqual([call[0] for call in self.calls], ["POST", "GET"])

    async def test_strict_unknown_fields_enums_and_metadata_types(self):
        item = await self.intake()
        bad = [("phase", value) for value in (None, "capture", {}, [], 1)]
        bad += [("failure_code", value) for value in ("private raw error", {}, [], True)]
        bad += [("acquisition_attempts", value) for value in (None, True, -1, 1.5, "1")]
        bad += [("retry_at", value) for value in (True, 1, {}, "secret", "2026-10-20T10:00:00",
                                                   "x" * 65, float("inf"), float("nan"))]
        bad += [("diagnostics", "private")]
        for key, value in bad:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                plugin.source_result(dict(item, **{key: value}))

    async def test_retry_reasons_are_precise_private_and_dedup_across_reconnect(self):
        item = await self.intake()
        for code, reason in plugin.SOURCE_FAILURES.items():
            if code == "exhausted":
                continue
            item.update(phase="acquisition_retry", failure_code=code, status="pending",
                        error="Bearer private-token https://private.invalid/trace",
                        retry_at="2026-10-20T10:00:00Z", acquisition_attempts=1)
            self.restart()
            await self.tick()
            text = self.bot.send_message.call_args.kwargs["text"]
            self.assertIn(reason, text)
            self.assertIn("ستُعاد محاولة الجلب تلقائياً", text)
            self.assertIn("لم تبدأ صياغة الخبر بعد", text)
            sent = self.bot.send_message.await_count
            item.update(retry_at="2026-10-20T10:01:00Z", acquisition_attempts=2)
            self.restart()
            await self.tick()
            self.assertEqual(self.bot.send_message.await_count, sent)
        self.assertNotIn("private", str(self.bot.send_message.call_args_list))
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)
        replies = self.rows("source_replies")
        self.assertEqual(len(replies), 8)  # Acceptance and one per phase/reason, never per attempt.
        self.assertEqual({row["state"] for row in replies}, {"sent"})

    async def test_acquisition_generation_publishing_and_confirmed_link(self):
        item = await self.intake()
        for phase, status, expected in (
                ("acquisition", "processing", "جارٍ جلب محتوى المقال"),
                ("generation", "processing", "جارٍ إعداد الخبر بالعربية"),
                ("publishing", "publishing", "لم يُؤكّد النشر بعد")):
            item.update(phase=phase, status=status, failure_code=None)
            self.restart()
            await self.tick()
            self.assertIn(expected, self.bot.send_message.call_args.kwargs["text"])
        item.update(phase="published", status="published", story_id=1,
                    publication_url="https://seharadar.com/one/")
        self.restart()
        await self.tick()
        self.assertIn("تم النشر", self.bot.send_message.call_args.kwargs["text"])
        self.assertIn(item["publication_url"], self.bot.send_message.call_args.kwargs["text"])
        sent = self.bot.send_message.await_count
        self.restart()
        await self.tick()
        self.assertEqual(self.bot.send_message.await_count, sent)
        self.assertEqual(self.rows("source_intake")[0]["state"], "done")

    async def test_terminal_reasons_exhaustion_and_operator_recovery_observation_limit(self):
        item = await self.intake()
        for code, reason in plugin.SOURCE_FAILURES.items():
            phase, text = plugin.source_notice(dict(item, phase="acquisition_failed", failure_code=code))
            self.assertEqual(phase, "acquisition_failed:" + code)
            self.assertIn(reason, text)
            self.assertIn("لن تُجرى محاولات تلقائية أخرى", text)
            self.assertIn("مراجعة المشغّل", text)
            self.assertNotIn("ستُتابع", text)
        item.update(phase="acquisition_failed", failure_code="exhausted", status="retired")
        self.restart()
        await self.tick()
        self.assertIn("استُنفدت", self.bot.send_message.call_args.kwargs["text"])
        self.assertEqual(self.rows("source_intake")[0]["state"], "done")
        item.update(phase="published", status="published", publication_url="https://seharadar.com/one/")
        self.calls.clear()
        self.bot.send_message.reset_mock()
        self.restart()
        await self.tick()
        self.assertEqual(self.calls, [])  # Terminal rows deliberately do not resume on operator recovery.
        self.bot.send_message.assert_not_awaited()
        # Explicit local observation re-arm uses GET only and keeps prior send barriers.
        with sqlite3.connect(self.voting.database) as db:
            db.execute("UPDATE source_intake SET state='accepted',retry_at=0 WHERE state='done'")
        await self.tick()
        self.assertEqual([method for method, _, _ in self.calls], ["GET"])
        self.assertIn(item["publication_url"], self.bot.send_message.call_args.kwargs["text"])

    async def test_retry_send_uncertainty_survives_restart_without_replay(self):
        item = await self.intake()
        item.update(phase="acquisition_retry", failure_code="browser_session")
        self.bot.send_message.side_effect = harness.TimedOut("private error")
        self.restart()
        await self.tick()
        self.assertEqual(self.rows("source_replies")[-1]["state"], "uncertain")
        self.bot.send_message.reset_mock(side_effect=True)
        self.restart()
        await self.tick()
        self.bot.send_message.assert_not_awaited()
        self.assertEqual(self.rows("source_replies")[-1]["state"], "uncertain")
        item.update(phase="acquisition_failed", failure_code="browser_session", status="retired")
        self.restart()
        await self.tick()
        self.bot.send_message.assert_awaited_once()  # New terminal phase, not a retry of the uncertain reply.

    async def test_invalid_new_shape_is_deferred_and_never_claims_publication(self):
        item = await self.intake()
        item.update(phase="published", status="published", publication_url=None)
        self.restart()
        await self.tick()
        self.assertEqual(self.rows("source_intake")[0]["state"], "accepted")
        self.assertIn("تعذّر تأكيد الطلب", self.bot.send_message.call_args.kwargs["text"])
        self.assertNotIn("تم النشر", self.bot.send_message.call_args.kwargs["text"])


if __name__ == "__main__":
    unittest.main()
