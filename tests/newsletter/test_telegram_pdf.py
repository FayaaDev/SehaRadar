"""Real-PDF intake checks using the existing offline Telegram harness."""
import asyncio
import copy
import importlib.util
from io import BytesIO
import sqlite3
import threading
import unittest
from unittest.mock import patch

if any(importlib.util.find_spec(name) is None for name in ("pypdf", "pypdfium2")):
    raise unittest.SkipTest("PDF checks require pypdf==6.21.2 and pypdfium2==5.14.0")

from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

import test_seha_bot as attachments


harness = attachments.harness
plugin = harness.plugin
URL = "https://EXAMPLE.org:443/report#original"
PDF_LIMIT = 10 * 1024 * 1024


def pdf(*pages, encrypted=False, padding=0):
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))
    for text in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        # Keep each PDF string below 32767 bytes, including boundary fixtures.
        operations = []
        for start in range(0, len(text), 1000):
            escaped = text[start:start + 1000].replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            operations.append(b"(" + escaped.encode("ascii") + b") Tj\n")
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 72 720 Td " + b"".join(operations) + b"ET\n"
                        + b"%" + b"x" * padding + b"\n")
        page[NameObject("/Contents")] = writer._add_object(stream)
    if encrypted:
        writer.encrypt("password")
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class TelegramPDFTests(unittest.IsolatedAsyncioTestCase):
    setUp = harness.FastTrackTests.setUp
    rows = harness.FastTrackTests.rows
    ready = harness.FastTrackTests.ready
    restart = harness.FastTrackTests.restart
    tick = harness.FastTrackTests.tick
    attachment = attachments.AttachmentPluginTests.attachment

    def document(self, raw=None, **metadata):
        self.attachment(pdf("Health report") if raw is None else raw,
                        file_name="report.PdF", **metadata)
        self.message.caption = "#source " + URL

    def test_real_extraction_page_join_and_exact_character_boundary(self):
        self.assertEqual(plugin.PDF_FILE_BYTES, PDF_LIMIT)
        self.assertEqual(plugin.pdf_document(pdf("First page", "Second page"), URL),
                         (URL, "First page\n\nSecond page", None))
        text = "a" * 100000
        self.assertEqual(plugin.pdf_document(pdf(text), URL), (URL, text, None))
        extracted = plugin.pdf_document(pdf("Text\x00more"), URL)[1]
        self.assertNotIn("\x00", extracted)
        self.assertEqual(extracted, "Textmore")
        # The separator itself counts toward the bound.
        with self.assertRaises(ValueError):
            plugin.pdf_document(pdf("a" * 50000, "b" * 49999), URL)

    async def test_large_pdf_reservation_restart_and_off_thread_extraction(self):
        self.document(pdf("First page", "Second page", padding=210000))
        self.assertGreater(len(self.raw), 400000)
        self.assertLess(len(self.raw), PDF_LIMIT)
        await self.voting.source(self.update, self.context)
        row = self.rows("source_intake")[0]
        self.assertEqual((row["state"], row["url"], row["file_id"], row["file_type"]),
                         ("downloading", URL, "native-file", "pdf"))
        self.bot.get_file.assert_not_awaited()
        self.restart()
        threads = []
        extract = plugin.pdf_document

        def observed(*args):
            threads.append(threading.get_ident())
            return extract(*args)

        with patch.object(plugin, "pdf_document", side_effect=observed):
            await self.tick()
        self.assertTrue(threads)
        self.assertTrue(all(thread != threading.get_ident() for thread in threads))
        self.assertEqual(self.calls[0], ("POST", "/api/telegram/fast-track?acquisition_version=1", {
            "bot_id": 987, "telegram_chat_id": plugin.CHAT_ID, "telegram_user_id": 321,
            "message_id": 17, "url": URL, "source_text": "First page\n\nSecond page"}))
        self.bot.get_file.assert_awaited_once_with("native-file", read_timeout=20, connect_timeout=10)

    async def test_missing_multiple_invalid_caption_never_downloads(self):
        for index, caption in enumerate((None, "#source", "#Source " + URL,
                "#sources " + URL, URL, "#source https://a.org/ https://b.org/",
                "#source ftp://example.org/report", "#source https://user:pass@example.org/",
                "#source https://example.org:0/report", "#source https://")):
            with self.subTest(caption=caption):
                self.document()
                self.message.message_id = 100 + index
                self.message.caption = caption
                await self.voting.source(self.update, self.context)
                await self.tick()
                self.bot.get_file.assert_not_awaited()
        self.request.assert_not_awaited()

    async def test_unreadable_or_invalid_page_text_never_posts(self):
        cases = {"malformed": b"%PDF-1.7\ninvalid", "encrypted": pdf("Readable", encrypted=True),
                 "no pages": pdf(), "empty page": pdf(""), "punctuation": pdf("... ---"),
                 "mixed scan": pdf("Readable", ""),
                 "overflow": pdf("a" * 100001)}
        for index, (name, raw) in enumerate(cases.items()):
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    plugin.pdf_document(raw, URL)
                self.document(raw)
                self.message.message_id = 200 + index
                await self.voting.source(self.update, self.context)
                await self.tick()
                self.assertEqual(self.rows("source_intake")[-1]["state"], "rejected")
        self.request.assert_not_awaited()

    async def test_declared_remote_and_streamed_size_bounds(self):
        for index, size in enumerate((PDF_LIMIT + 1, 0, None, True)):
            with self.subTest(declared=size):
                self.document(file_size=size)
                self.message.message_id = 300 + index
                await self.voting.source(self.update, self.context)
                await self.tick()
                self.assertEqual(self.rows("source_intake")[-1]["state"], "rejected")
                self.bot.get_file.assert_not_awaited()
        for index, kind in enumerate(("remote", "stream")):
            with self.subTest(case=kind):
                self.document()
                self.message.message_id = 400 + index
                if kind == "remote":
                    self.file.file_size = PDF_LIMIT + 1
                else:
                    self.raw = b"x" * (PDF_LIMIT + 1)
                await self.voting.source(self.update, self.context)
                await self.tick()
                self.assertEqual(self.rows("source_intake")[-1]["state"], "rejected")
                if kind == "remote":
                    self.file.download_to_memory.assert_not_awaited()
        self.request.assert_not_awaited()

    async def test_saved_payload_retry_and_replay_preserve_caption_and_file(self):
        self.document()
        normal = self.request.side_effect
        self.request.side_effect = ConnectionError("private")
        await self.voting.source(self.update, self.context)
        self.message.caption = "#source https://example.org/replacement"
        self.message.document.file_id = "replacement-file"
        self.message.document.file_name = "replacement.txt"
        await self.voting.source(self.update, self.context)
        await self.tick()
        payload = copy.deepcopy(self.request.call_args.args[2])
        self.assertEqual(payload["url"], URL)
        self.assertEqual(payload["source_text"], "Health report")
        self.restart()
        self.request.side_effect = normal
        await self.tick()
        self.assertEqual(self.calls[0][2], payload)
        row = self.rows("source_intake")[0]
        self.assertEqual((row["file_id"], row["file_type"], row["url"]), ("native-file", "pdf", URL))
        await self.voting.source(self.update, self.context)
        self.restart()
        await self.tick()
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)
        self.bot.get_file.assert_awaited_once_with("native-file", read_timeout=20, connect_timeout=10)

    async def test_cancelled_download_resumes_after_restart(self):
        self.document()
        await self.voting.source(self.update, self.context)
        download = self.file.download_to_memory.side_effect
        self.file.download_to_memory.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.tick()
        self.restart()
        self.file.download_to_memory.side_effect = download
        await self.tick()
        self.assertEqual(self.calls[0][2]["source_text"], "Health report")

    async def test_source_413_is_terminal_preserving_payload_and_notice_history(self):
        self.document()
        await self.voting.source(self.update, self.context)
        self.request.side_effect = ConnectionError("private")
        await self.tick()
        before = self.rows("source_intake")[0]
        messages = self.rows("source_messages")
        history = self.rows("source_replies")
        self.assertEqual(before["state"], "pending")
        self.assertEqual(before["source_text"], "Health report")
        self.assertEqual(history[0]["phase"], "deferred")
        payload = copy.deepcopy(self.request.call_args.args[2])

        self.restart()
        self.request.side_effect = plugin.BackendRejected(413)
        await self.tick()
        after = self.rows("source_intake")[0]
        self.assertEqual(after["state"], "rejected")
        for key in before.keys() - {"state", "retry_at"}:
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(self.request.call_args.args[2], payload)
        self.assertEqual(self.rows("source_messages"), messages)
        replies = self.rows("source_replies")
        self.assertEqual(replies[:-1], [dict(row, retry_at=0) for row in history])
        self.assertEqual(replies[-1]["phase"], "rejected")
        self.assertEqual(replies[-1]["text"],
                         "حجم طلب المصدر أكبر من الحد المسموح؛ توقّفت المحاولات. أرسل نصاً أقصر في رسالة جديدة.\n" + URL)
        self.assertEqual(replies[-1]["state"], "sent")

        self.message.caption = "#source https://example.org/replacement"
        await self.voting.source(self.update, self.context)
        self.restart()
        await self.tick()
        await self.tick()
        self.assertEqual(self.request.await_count, 2)  # Transient retry, then terminal 413.
        self.bot.get_file.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_count, 2)  # Deferred and rejected, once each.
        self.assertEqual(self.rows("source_replies"), [dict(row, retry_at=0) for row in replies])
        self.assertEqual(self.rows("source_messages"), messages)
        self.assertEqual(self.rows("source_intake")[0], dict(after, retry_at=0))

    async def test_legacy_intake_migrates_without_changing_text_document(self):
        self.attachment(b"Source: https://example.org/report\nHeadline: Health\nBody")
        await self.voting.source(self.update, self.context)
        with sqlite3.connect(self.voting.database) as db:
            db.execute("ALTER TABLE source_intake DROP COLUMN file_type")
        self.restart()
        self.assertIsNone(self.rows("source_intake")[0]["file_type"])
        await self.tick()
        self.assertEqual(self.calls[0][2]["source_text"], self.raw.decode())
        self.assertEqual(self.calls[0][2]["source_title"], "Health")

    async def test_image_reply_to_reserved_pdf_uses_original_source_message(self):
        await attachments.ReplyImagePluginTests.prepare(self, source_state="done")
        self.source.document.file_name = "report.PDF"
        self.source.caption = "#source " + URL
        with sqlite3.connect(self.voting.database) as db:
            db.execute("UPDATE source_intake SET file_type='pdf',url=?", (URL,))
        self.assertTrue(plugin.image_reply(self.message))
        await self.voting.image(self.update, self.context)
        await attachments.ReplyImagePluginTests.tick(self)
        self.assertEqual(self.calls[0][1], "/api/telegram/fast-track/image")
        self.assertEqual(self.calls[0][2]["source_message_id"], 17)
        self.assertEqual(self.rows("image_intake")[0]["state"], "done")


if __name__ == "__main__":
    unittest.main()
