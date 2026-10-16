"""Offline native Telegram pagination: synthetic PTB objects, no Telegram network."""
import copy
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock

import test_hermes_voting as fixtures

plugin = fixtures.plugin


class VotePaginationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.items = [{**copy.deepcopy(fixtures.ITEM), "ghost_post_id": f"{i:024x}"} for i in range(1, 24)]
        self.calls = []
        self.sent = []
        self.actor = NS(id=321, is_bot=False)
        self.bot = NS(id=987, get_chat_member=AsyncMock(return_value=NS(status="member")))
        self.context = NS(bot=self.bot, args=[])

        async def reply(text, **kwargs):
            message = NS(message_id=len(self.sent) + 100, chat=NS(id=plugin.CHAT_ID),
                         from_user=NS(id=987, is_bot=True), sender_chat=None,
                         text=text, edit_reply_markup=AsyncMock(), reply_text=AsyncMock(side_effect=reply))
            self.sent.append(message)
            return message

        self.message = NS(chat=NS(id=plugin.CHAT_ID), message_id=50, sender_chat=None,
                          reply_text=AsyncMock(side_effect=reply))
        self.update = NS(callback_query=None, effective_message=self.message, effective_user=self.actor)

        async def request(method, path, payload=None):
            from urllib.parse import parse_qs, urlsplit
            self.calls.append((method, path, payload))
            self.assertEqual(method, "GET", "Navigation must NEVER mutate")
            query = parse_qs(urlsplit(path).query)
            size = int(query["limit"][0])
            if "page" not in query:
                return {"drafts": copy.deepcopy(self.items[:size])}
            page = int(query["page"][0])
            return self.result(page, size)

        self.saved_request = request
        self.request = AsyncMock(side_effect=request)
        self.voting = plugin.Voting(self.temp.name, "https://seharadar.com", self.request,
                                    fixtures.Button, fixtures.Markup)

    def result(self, page=1, size=5):
        return {"drafts": copy.deepcopy(self.items[(page - 1) * size:page * size]),
                "total": len(self.items), "page": page, "pages": max(1, (len(self.items) + size - 1) // size),
                "page_size": size, "has_more": page * size < len(self.items)}

    def summary(self):
        summaries = [m for m in self.sent if "الإجمالي" in m.text]
        self.assertTrue(summaries, "Native /votes must display accurate pending total and page")
        return summaries[0]

    async def test_command_count_and_navigation_are_read_only_with_issued_message_binding(self):
        await self.voting.command(self.update, self.context)
        summary = self.summary()
        self.assertIn("23", summary.text)
        self.assertIn("1/5", summary.text)
        controls = summary.edit_reply_markup.call_args.kwargs["reply_markup"].inline_keyboard[0]
        self.assertEqual([b.text for b in controls], ["التالي ←"])
        self.assertLessEqual(len(controls[0].callback_data.encode()), 64)
        query = NS(id="navigation-1", data=controls[0].callback_data, message=summary, from_user=self.actor,
                   answer=AsyncMock(), edit_message_text=AsyncMock())
        self.update.callback_query = query
        await self.voting.navigate(self.update, self.context)
        self.assertEqual(self.calls[-1], ("GET", "/api/telegram/drafts?limit=5&page=2", None))
        self.assertIn("2/5", query.edit_message_text.call_args.args[0])
        markup = query.edit_message_text.call_args.kwargs["reply_markup"]
        self.assertEqual([b.text for b in markup.inline_keyboard[0]], ["→ السابق", "التالي ←"])
        self.assertTrue(all(c[0] == "GET" for c in self.calls))
        # The five new cards keep existing source/editor links and vote buttons.
        self.assertEqual(len([m for m in self.sent if "المصدر:" in m.text]), 10)

    async def test_new_command_invalidates_previous_navigation_for_same_actor_bot(self):
        await self.voting.command(self.update, self.context)
        old = self.summary()
        data = old.edit_reply_markup.call_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
        await self.voting.command(self.update, self.context)
        query = NS(id="old-card", data=data, message=old, from_user=self.actor,
                   answer=AsyncMock(), edit_message_text=AsyncMock())
        self.update.callback_query = query
        self.request.reset_mock()
        await self.voting.callback(self.update, self.context)
        self.request.assert_not_awaited()
        self.assertEqual(self.sent[-1].text, plugin.NAV_STALE)

    async def test_navigation_rejects_invalid_callback_identity_without_read(self):
        await self.voting.command(self.update, self.context)
        summary = self.summary()
        data = summary.edit_reply_markup.call_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
        query = NS(id="x" * 129, data=data, message=summary, from_user=self.actor,
                   answer=AsyncMock(), edit_message_text=AsyncMock())
        self.update.callback_query = query
        self.request.reset_mock()
        await self.voting.callback(self.update, self.context)
        self.request.assert_not_awaited()
        query.edit_message_text.assert_not_awaited()

    async def test_factory_exposes_native_menu_dispatch_without_new_consumer(self):
        import os
        import sys
        from types import ModuleType
        from unittest.mock import Mock, patch
        constants = ModuleType("hermes_constants")
        constants.get_hermes_home = lambda: Path(self.temp.name)
        def spawn(coro, **kwargs):
            coro.close()
            return NS(done=lambda: False)
        ctx = NS(profile_name="seha-bot", register_platform_handler=Mock(), register_tool=Mock(),
                 spawn_task=Mock(side_effect=spawn))
        with patch.dict(sys.modules, {"hermes_constants": constants, **fixtures.telegram_modules()}), patch.dict(
                os.environ, {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "offline-test-token"}, clear=True):
            plugin.register(ctx)
            app = NS(add_handler=Mock(), bot_data={})
            ctx.register_platform_handler.call_args.args[1](app, object())
        self.assertIn("seha_votes", app.bot_data)
        entrypoint = app.bot_data["seha_votes"]
        entrypoint.__self__.request = self.request
        await entrypoint(self.update, self.context, 5)
        self.assertIn("23", self.summary().text)
        self.assertEqual(app.add_handler.call_count, 2)

    async def issue_query(self):
        self.update.callback_query = None
        await self.voting.command(self.update, self.context)
        summary = self.sent[-6]  # summary followed by five voting cards
        data = summary.edit_reply_markup.call_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
        query = NS(id="navigation-1", data=data, message=summary, from_user=self.actor,
                   answer=AsyncMock(), edit_message_text=AsyncMock())
        self.update.callback_query = query
        self.request.reset_mock()
        self.calls.clear()
        return query

    async def test_navigation_in_flight_cannot_revive_after_new_command(self):
        import asyncio
        query = await self.issue_query()
        original = self.request.side_effect
        entered, resume = asyncio.Event(), asyncio.Event()
        async def delayed(method, path, payload=None):
            if "page=2" in path:
                entered.set()
                await resume.wait()
            return await original(method, path, payload)
        self.request.side_effect = delayed
        task = asyncio.create_task(self.voting.callback(self.update, self.context))
        await entered.wait()
        self.update.callback_query = None
        await self.voting.command(self.update, self.context)
        latest = self.sent[-6]
        resume.set()
        await task
        query.edit_message_text.assert_not_awaited()
        with sqlite3.connect(self.voting.database) as db:
            self.assertEqual(db.execute("SELECT message FROM navigation").fetchall(), [(latest.message_id,)])

    async def test_concurrent_duplicate_navigation_fetches_and_renders_once(self):
        import asyncio
        query = await self.issue_query()
        original = self.request.side_effect
        entered, resume = asyncio.Event(), asyncio.Event()
        async def delayed(method, path, payload=None):
            entered.set()
            await resume.wait()
            return await original(method, path, payload)
        self.request.side_effect = delayed
        first = asyncio.create_task(self.voting.callback(self.update, self.context))
        await entered.wait()
        await self.voting.callback(self.update, self.context)
        self.assertEqual(self.request.await_count, 1)
        resume.set()
        await first
        query.edit_message_text.assert_awaited_once()
        self.assertEqual(len([m for m in self.sent if "المصدر:" in m.text]), 10)

    async def test_previous_next_last_page_and_callback_replay_survive_restart(self):
        query = await self.issue_query()
        self.voting = plugin.Voting(self.temp.name, "https://seharadar.com", self.request,
                                    fixtures.Button, fixtures.Markup)
        for expected in (2, 3, 4, 5):
            old = query.data
            await self.voting.callback(self.update, self.context)
            text = query.edit_message_text.call_args.args[0]
            self.assertIn(f"{expected}/5", text)
            markup = query.edit_message_text.call_args.kwargs["reply_markup"]
            controls = markup.inline_keyboard[0]
            self.assertTrue(all(len(b.callback_data.encode()) <= 64 for b in controls))
            before = self.request.await_count
            # Old nonce cannot read again, even with a fresh callback ID.
            query.data, query.id = old, f"replay-{expected}"
            await self.voting.callback(self.update, self.context)
            self.assertEqual(self.request.await_count, before)
            if expected < 5:
                query.data = controls[-1].callback_data
        self.assertEqual([b.text for b in controls], ["→ السابق"])
        query.data = controls[0].callback_data
        await self.voting.callback(self.update, self.context)
        self.assertIn("4/5", query.edit_message_text.call_args.args[0])

    async def test_zero_one_twenty_and_over_twenty_have_exact_counts(self):
        all_items = self.items.copy()
        for total in (0, 1, 20, 21):
            self.items = all_items[:total]
            self.context.args = ["20"]
            self.sent.clear()
            await self.voting.command(self.update, self.context)
            summary = self.summary()
            self.assertIn(f"الإجمالي المعلّق: {total}", summary.text)
            self.assertIn(f"1/{max(1, (total + 19) // 20)}", summary.text)
            self.assertEqual(len([m for m in self.sent if "المصدر:" in m.text]), min(20, total))
            if total <= 20:
                summary.edit_reply_markup.assert_not_awaited()

    async def test_legacy_response_warns_total_unknown_and_keeps_old_syntax(self):
        self.request.side_effect = None
        self.request.return_value = {"drafts": [copy.deepcopy(fixtures.ITEM)]}
        for size in (1, 5, 20):
            self.sent.clear()
            self.context.args = [str(size)]
            await self.voting.command(self.update, self.context)
            self.assertEqual(self.sent[0].text, plugin.UPGRADE_UNAVAILABLE)
            self.assertFalse(any("الإجمالي المعلّق:" in m.text for m in self.sent))
            self.assertIn(f"/api/telegram/drafts?limit={size}", [c.args[1] for c in self.request.call_args_list])
            self.assertEqual(len([m for m in self.sent if "المصدر:" in m.text]), 1)

    async def test_group_bot_message_actor_nonce_and_membership_binding_fail_closed(self):
        query = await self.issue_query()
        summary = query.message
        original = query.data
        changes = [
            (summary.chat, "id", -99), (summary, "message_id", 999),
            (summary.from_user, "id", 555), (summary.from_user, "is_bot", False),
            (summary, "sender_chat", NS(id=55)), (self.bot, "id", 333),
            (self.actor, "id", 322), (self.actor, "is_bot", True),
            (self.actor, "id", 777000), (self.actor, "id", 1087968824),
        ]
        for target, key, value in changes:
            old = getattr(target, key)
            setattr(target, key, value)
            await self.voting.callback(self.update, self.context)
            self.request.assert_not_awaited()
            setattr(target, key, old)
        for data in ("seha_vote:nav:" + "b" * 24 + ":next", original + ":post", "seha_vote:nav:" + "a" * 80 + ":next",
                     original.replace(":next", ":like"), original.replace(":next", ":prev"), None):
            query.data = data
            await self.voting.callback(self.update, self.context)
            self.request.assert_not_awaited()
        # Forged previous consumes the nonce safely; reissue before membership cases.
        query = await self.issue_query()
        for status in ("left", "kicked", "restricted"):
            self.bot.get_chat_member.return_value = NS(status=status, is_member=False)
            await self.voting.callback(self.update, self.context)
            self.request.assert_not_awaited()
        self.bot.get_chat_member.side_effect = TimeoutError("private token")
        await self.voting.callback(self.update, self.context)
        self.request.assert_not_awaited()
        query.answer.assert_awaited()
        self.bot.get_chat_member.side_effect = None
        self.bot.get_chat_member.return_value = NS(status="restricted", is_member=True)
        await self.voting.callback(self.update, self.context)
        self.assertEqual(self.request.await_count, 1)

    async def test_backend_failure_and_stale_page_never_emit_cards_or_retry(self):
        for result in (TimeoutError("secret"), ValueError("secret"), {"drafts": []},
                       {"drafts": [], "total": 0, "page": 2, "pages": 1, "page_size": 5, "has_more": False}):
            self.request.side_effect = self.saved_request
            query = await self.issue_query()
            before = len([m for m in self.sent if "المصدر:" in m.text])
            if isinstance(result, Exception):
                self.request.side_effect = result
            else:
                self.request.side_effect = None
                self.request.return_value = result
            await self.voting.callback(self.update, self.context)
            self.assertEqual(self.request.await_count, 1)
            query.edit_message_text.assert_not_awaited()
            self.assertEqual(len([m for m in self.sent if "المصدر:" in m.text]), before)
            self.assertIn(self.sent[-1].text, (plugin.NAV_FAILURE, plugin.NAV_STALE, plugin.UPGRADE_UNAVAILABLE))
            self.assertNotIn("secret", self.sent[-1].text)
            await self.voting.callback(self.update, self.context)
            self.assertEqual(self.request.await_count, 1)

    def test_metadata_validation_rejects_inconsistent_types_totals_and_ineligible_items(self):
        good = self.result()
        changes = [("total", True), ("total", -1), ("total", 4), ("page", 0), ("page", 2),
                   ("pages", 1), ("pages", True), ("page_size", "5"), ("has_more", 1),
                   ("has_more", False), ("drafts", good["drafts"][:4]),
                   ("drafts", [good["drafts"][0]] * 5)]
        for key, value in changes:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.voting.listing({**good, key: value}, 5, 1)
        for label in ("like", "ignore"):
            data = copy.deepcopy(good)
            data["drafts"][0]["feedback"] = {"label": label, "event_id": 9}
            with self.assertRaises(ValueError):
                self.voting.listing(data, 5, 1)
        data = copy.deepcopy(good)
        data["drafts"][0]["action"] = {"ghost_post_id": data["drafts"][0]["ghost_post_id"], "status": "uncertain"}
        with self.assertRaises(ValueError):
            self.voting.listing(data, 5, 1)
