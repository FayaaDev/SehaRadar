"""Acquisition-contract regressions using the existing offline native plugin harness."""
import asyncio
import copy
import sqlite3
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import test_hermes_voting as harness


plugin = harness.plugin


class AttachmentPluginTests(unittest.IsolatedAsyncioTestCase):
    setUp = harness.FastTrackTests.setUp
    rows = harness.FastTrackTests.rows
    ready = harness.FastTrackTests.ready
    restart = harness.FastTrackTests.restart
    tick = harness.FastTrackTests.tick

    def attachment(self, raw=None, **metadata):
        self.raw = raw if raw is not None else (
            "# تقرير صحي\nSource: https://example.org/report\n"
            "Image: https://example.org/photo.png\n\nنص التقرير كاملاً.\n").encode()
        self.message.text, self.message.caption = None, "#source https://example.org/caption-image.png"
        self.message.document = NS(file_id="native-file", file_name="report.md", file_size=len(self.raw))
        for key, value in metadata.items():
            setattr(self.message.document, key, value)

        async def download(output, **kwargs):
            output.write(self.raw)

        self.file = NS(file_size=len(self.raw), download_to_memory=AsyncMock(side_effect=download))
        self.bot.get_file = AsyncMock(return_value=self.file)

    async def test_native_download_entire_payload_single_source_and_replay(self):
        self.attachment()
        await self.voting.source(self.update, self.context)
        self.restart()  # File identity survives before download.
        await self.tick()
        payload = self.calls[0][2]
        self.assertEqual(payload, {"bot_id": 987, "telegram_chat_id": plugin.CHAT_ID,
            "telegram_user_id": 321, "message_id": 17, "url": "https://example.org/report",
            "source_text": self.raw.decode(), "source_title": "تقرير صحي"})
        self.bot.get_file.assert_awaited_once_with("native-file", read_timeout=20, connect_timeout=10)
        self.file.download_to_memory.assert_awaited_once()
        await self.voting.source(self.update, self.context)
        self.restart()
        await self.tick()
        self.assertEqual([call[0] for call in self.calls], ["POST", "GET"])
        self.assertEqual(len(self.rows("source_intake")), 1)
        self.bot.get_file.assert_awaited_once()

    async def test_saved_text_retries_identically_without_redownload(self):
        self.attachment(b"Source: https://example.org/report\nHeadline: Health news\nFull article")
        normal = self.request.side_effect
        self.request.side_effect = ConnectionError("secret token")
        await self.voting.source(self.update, self.context)
        await self.tick()
        original = self.request.call_args.args[2].copy()
        self.restart()
        self.request.side_effect = normal
        await self.tick()
        self.assertEqual(self.calls[0][2], original)
        self.bot.get_file.assert_awaited_once()
        self.assertEqual(original["source_title"], "Health news")

    async def test_invalid_documents_visible_private_and_never_submitted(self):
        cases = [(b"\xff", {}), (b"Source: https://example.org/\n\x00body", {}),
                 (b"Article without source", {}), (b"Source: ftp://example.org/\nbody", {}),
                 (b"Source: https://example.org/\n# Title\nImage: https://image.org/", {}),
                 (b"Source: https://example.org/\n...", {}),
                 (b"Source: https://example.org/\nbody", {"file_name": "image.png"}),
                 (b"body", {"file_size": plugin.SOURCE_FILE_BYTES + 1}),
                 (b"body", {"file_size": None}),
                 (("Source: https://example.org/\n" + "a" * 100000).encode(), {}),
                 (("Source: https://example.org/\nHeadline: " + "a" * 501 + "\nbody").encode(), {})]
        for index, (raw, metadata) in enumerate(cases):
            with self.subTest(index=index):
                self.message.message_id = 100 + index
                self.attachment(raw, **metadata)
                await self.voting.source(self.update, self.context)
                await self.tick()
                self.assertEqual(self.rows("source_intake")[-1]["state"], "rejected")
                self.assertEqual(self.bot.send_message.call_args.kwargs["text"], plugin.SOURCE_FILE_ERROR)
        self.request.assert_not_awaited()

    async def test_actual_download_bound_and_download_error(self):
        for index, failure in enumerate((None, RuntimeError("secret https://api.telegram.org/token"))):
            self.attachment()
            self.message.message_id = 200 + index
            self.file.file_size = 10
            if failure:
                self.bot.get_file.side_effect = failure
            else:
                self.raw = b"x" * (plugin.SOURCE_FILE_BYTES + 1)
            await self.voting.source(self.update, self.context)
            await self.tick()
            self.assertEqual(self.rows("source_intake")[-1]["state"], "rejected")
            self.assertEqual(self.bot.send_message.call_args.kwargs["text"], plugin.SOURCE_FILE_ERROR)
        self.request.assert_not_awaited()

    async def test_membership_and_edits_precede_download(self):
        self.attachment()
        self.bot.get_chat_member.return_value = NS(status="left")
        await self.voting.source(self.update, self.context)
        self.bot.get_chat_member.return_value = NS(status="member")
        self.message.edit_date = 1
        await self.voting.source(self.update, self.context)
        await self.tick()
        self.assertEqual(self.rows("source_messages"), [])
        self.bot.get_file.assert_not_awaited()

    async def test_conflict_is_visible_final_and_preserves_saved_text(self):
        self.attachment()
        self.request.side_effect = plugin.BackendRejected(409)
        await self.voting.source(self.update, self.context)
        await self.tick()
        self.assertEqual(self.rows("source_intake")[0]["source_text"], self.raw.decode())
        self.assertIn("لم يتغيّر الطلب الأصلي", self.bot.send_message.call_args.kwargs["text"])
        self.restart()
        await self.tick()
        self.request.assert_awaited_once()

    async def test_interrupted_download_resumes_from_durable_file_identity(self):
        self.attachment(file_name="report.TXT")
        await self.voting.source(self.update, self.context)
        download = self.file.download_to_memory.side_effect
        self.file.download_to_memory.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.tick()
        self.assertEqual(self.rows("source_intake")[0]["state"], "downloading")
        self.restart()
        self.file.download_to_memory.side_effect = download
        await self.tick()
        self.assertEqual(self.calls[0][2]["source_text"], self.raw.decode())

    async def test_declared_type_and_size_rejected_before_download(self):
        for index, metadata in enumerate(({"file_name": "photo.jpg"}, {"file_size": 400001},
                                         {"file_size": 0}, {"file_size": True})):
            self.attachment(**metadata)
            self.message.message_id = 300 + index
            await self.voting.source(self.update, self.context)
            await self.tick()
            self.bot.get_file.assert_not_awaited()
        self.request.assert_not_awaited()

    def test_optional_title_and_metadata_validation(self):
        self.assertEqual(plugin.source_document(b"Source: https://example.org/\nBody")[2], None)
        self.assertEqual(plugin.source_document(b"# Heading\nHeadline: Preferred\nSource: https://example.org/\nBody")[2], "Preferred")
        with self.assertRaises(ValueError):
            plugin.source_document(b"Source: https://a.org/\nSource: https://b.org/\nBody")
        prefix = "Source: https://example.org/\nHeadline: " + "a" * 500 + "\n"
        text = prefix + "ع" * (100000 - len(prefix))
        self.assertEqual(plugin.source_document(text.encode())[1], text)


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
