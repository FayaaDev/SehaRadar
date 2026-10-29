"""Synthetic native-Hermes/PTB adapter checks; no SDK, network, or live writes."""
import asyncio
import copy
from datetime import timedelta
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch
from urllib.error import HTTPError, URLError


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("seha_voting_plugin", ROOT / "deployment/hermes-seha-voting/__init__.py")
plugin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plugin)
POST = "a" * 24
PUBLISHED = {"ghost_post_id": POST, "status": "published", "url": "https://seharadar.com/public-news/"}
ITEM = {"story_id": 7, "ghost_post_id": POST, "title": "عنوان <b>حالي</b>",
        "html": '<p>نص &amp; خبر</p><script>secret script</script><style>hidden</style>'
                '<p><a href="javascript:evil()">رابط</a></p>',
        "source_url": "https://example.org/source", "feedback": {"label": None, "event_id": None},
        "action": None}


class Button:
    def __init__(self, text, callback_data):
        self.text, self.callback_data = text, callback_data


class Markup:
    def __init__(self, rows):
        self.inline_keyboard = rows


class Handler:
    def __init__(self, *args, **kwargs):
        self.args, self.kwargs = args, kwargs


class Filter:
    def __init__(self, label="image-reply"):
        self.label = label

    def __and__(self, other):
        return Filter(("and", self.label, other.label))

    def __or__(self, other):
        return Filter(("or", self.label, other.label))


class NetworkError(Exception):
    pass


class TimedOut(NetworkError):
    pass


class BadRequest(NetworkError):
    pass


class Forbidden(Exception):
    pass


class RetryAfter(Exception):
    def __init__(self, retry_after):
        self.retry_after = retry_after


def telegram_modules():
    telegram = ModuleType("telegram")
    telegram.InlineKeyboardButton, telegram.InlineKeyboardMarkup = Button, Markup
    telegram.ForceReply = lambda **kwargs: NS(force_reply=True, **kwargs)
    ext = ModuleType("telegram.ext")
    ext.CommandHandler = ext.CallbackQueryHandler = ext.MessageHandler = Handler
    ext.filters = NS(UpdateType=NS(MESSAGE=Filter("new-message")), MessageFilter=Filter,
                     Regex=lambda pattern: Filter(("text", pattern)),
                     CaptionRegex=lambda pattern: Filter(("caption", pattern)))
    errors = ModuleType("telegram.error")
    errors.BadRequest, errors.Forbidden, errors.RetryAfter = BadRequest, Forbidden, RetryAfter
    errors.NetworkError, errors.TimedOut = NetworkError, TimedOut
    return {"telegram": telegram, "telegram.ext": ext, "telegram.error": errors}


class VotingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.calls = []
        self.item = copy.deepcopy(ITEM)

        async def request(method, path, payload=None):
            self.calls.append((method, path, copy.deepcopy(payload)))
            if method == "POST" and path.endswith("/publish"):
                return PUBLISHED.copy()
            if method == "POST":
                self.item["feedback"] = {"label": None if payload["label"] == "clear" else payload["label"], "event_id": 9}
                action = PUBLISHED.copy() if payload["label"] == "like" else {
                    "ghost_post_id": POST, "status": "deleted"}
                return {"feedback": self.item["feedback"].copy(), "event_id": 9, "replayed": False,
                        "action": action}
            if path.startswith("/api/telegram/drafts?"):
                return {"drafts": [copy.deepcopy(self.item)]}
            return copy.deepcopy(self.item)

        self.request = AsyncMock(side_effect=request)
        self.voting = plugin.Voting(self.temp.name, "https://seharadar.com", self.request, Button, Markup)
        self.actor = NS(id=321, is_bot=False)
        self.bot = NS(id=987, get_chat_member=AsyncMock(return_value=NS(status="member")),
                      edit_message_text=AsyncMock())
        self.context = NS(bot=self.bot, args=[])
        self.sent = NS(message_id=11, edit_reply_markup=AsyncMock())
        self.message = NS(chat=NS(id=plugin.CHAT_ID), message_id=11, sender_chat=None,
                          from_user=NS(id=987, is_bot=True), reply_text=AsyncMock(return_value=self.sent))
        self.query = NS(id="callback-1", data="", message=self.message, from_user=self.actor,
                        answer=AsyncMock(), edit_message_text=AsyncMock())
        self.update = NS(callback_query=None, effective_message=self.message, effective_user=self.actor)

    async def issue(self):
        self.update.callback_query = None
        await self.voting.command(self.update, self.context)
        self.bot.get_chat_member.assert_awaited_with(chat_id=plugin.CHAT_ID, user_id=321)
        markup = self.sent.edit_reply_markup.call_args.kwargs["reply_markup"]
        self.query.data = markup.inline_keyboard[0][0].callback_data
        self.update.callback_query = self.query
        self.request.reset_mock()
        self.calls.clear()
        self.message.reply_text.reset_mock()
        return markup

    async def test_command_sanitizes_and_issues_bound_cards(self):
        markup = await self.issue()
        # Commands and card edits explicitly neutralize global PTB parse-mode defaults.
        self.assertEqual([b.text for row in markup.inline_keyboard for b in row],
                         ["👍 يستحق", "👎 لا يستحق", "يستحق مع تقييم مخاطر"])
        self.assertEqual([b.callback_data.rsplit(":", 1)[1] for row in markup.inline_keyboard for b in row],
                         ["like", "ignore", "statement"])
        self.assertLessEqual(len(self.query.data.encode()), 64)
        with sqlite3.connect(self.voting.database) as db:
            self.assertEqual(db.execute("SELECT chat,message,bot,post FROM cards").fetchone(),
                             (plugin.CHAT_ID, 11, 987, POST))
        self.assertEqual(os.stat(self.voting.database).st_mode & 0o777, 0o600)
        text = self.voting.card(plugin.draft(self.item))
        self.assertIn("نص & خبر", text)
        for hidden in ("secret script", "hidden", "javascript:", "<p>", "<a"):
            self.assertNotIn(hidden, text)
        self.assertIn(f"https://seharadar.com/ghost/#/editor/post/{POST}", text)

    async def statement_prompt(self):
        markup = await self.issue()
        self.query.data = markup.inline_keyboard[0][2].callback_data
        self.sent.message_id = 50

        async def prompt(*args, **kwargs):
            self.query.answer.assert_awaited()
            self.assertTrue(kwargs["reply_markup"].force_reply)
            self.request.assert_not_awaited()
            return self.sent

        self.message.reply_text.side_effect = prompt
        with patch.dict(sys.modules, telegram_modules()):
            await self.voting.callback(self.update, self.context)
            await self.voting.callback(self.update, self.context)
        self.message.reply_text.assert_awaited_once()
        self.message.reply_text.side_effect = None
        self.request.assert_not_awaited()
        self.reply = NS(chat=NS(id=plugin.CHAT_ID), message_id=60, from_user=self.actor,
                        sender_chat=None, text="  بيان الخبراء  ", edit_date=None,
                        reply_text=AsyncMock(), reply_to_message=NS(message_id=50,
                            chat=NS(id=plugin.CHAT_ID), from_user=NS(id=self.bot.id, is_bot=True)))
        self.update = NS(message=self.reply, effective_message=self.reply, effective_user=self.actor,
                         callback_query=None)

    def restart_statement(self):
        self.voting = plugin.Voting(self.temp.name, "https://seharadar.com", self.request, Button, Markup)

    def statement_row(self):
        with sqlite3.connect(self.voting.database) as db:
            db.row_factory = sqlite3.Row
            return dict(db.execute("SELECT * FROM statement_prompts").fetchone())

    async def test_statement_restart_freezes_text_and_original_click_card_reply(self):
        await self.statement_prompt()
        self.restart_statement()
        await self.voting.statement(self.update, self.context)
        self.assertEqual(self.statement_row()["state"], "pending")
        self.reply.text, self.reply.message_id = "replacement", 61
        await self.voting.statement(self.update, self.context)
        self.restart_statement()
        await self.voting.statement_tick(self.bot, lambda: True)
        self.assertEqual(self.calls, [("POST", f"/api/telegram/posts/{POST}/feedback", {
            "telegram_user_id": 321, "telegram_chat_id": plugin.CHAT_ID, "callback_id": "callback-1",
            "message_id": 11, "label": "like", "statement": "بيان الخبراء", "statement_message_id": 60})])
        self.assertEqual(self.statement_row()["state"], "done")
        self.restart_statement()
        await self.voting.statement_tick(self.bot, lambda: True)
        self.assertEqual(len(self.calls), 1)

    async def test_statement_success_acknowledges_original_card_once(self):
        await self.statement_prompt()
        await self.voting.statement(self.update, self.context)
        await self.voting.statement_tick(self.bot, lambda: True)
        self.bot.edit_message_text.assert_awaited_once_with(
            chat_id=plugin.CHAT_ID, message_id=11, text=plugin.action_text(PUBLISHED),
            reply_markup=None, parse_mode=None, disable_web_page_preview=True)
        self.assertIsNone(self.statement_row()["card_text"])
        self.restart_statement()
        await self.voting.statement_tick(self.bot, lambda: True)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.bot.edit_message_text.await_count, 1)

    async def test_statement_card_edit_lost_response_restarts_without_republishing(self):
        await self.statement_prompt()
        await self.voting.statement(self.update, self.context)

        async def lost_edit(**kwargs):
            self.assertEqual(self.statement_row()["state"], "done")
            self.assertEqual(self.statement_row()["card_text"], plugin.action_text(PUBLISHED))
            raise TimeoutError("Telegram applied the edit but response was lost")

        self.bot.edit_message_text.side_effect = lost_edit
        await self.voting.statement_tick(self.bot, lambda: True)
        original_edit = self.bot.edit_message_text.call_args
        self.assertEqual(self.statement_row()["state"], "done")
        self.assertGreater(self.statement_row()["card_retry_at"], plugin.time.time())
        self.restart_statement()
        await self.voting.statement_tick(self.bot, lambda: True)
        self.assertEqual(self.bot.edit_message_text.await_count, 1)
        with sqlite3.connect(self.voting.database) as db:
            db.execute("UPDATE statement_prompts SET card_retry_at=0")
        with patch.dict(sys.modules, telegram_modules()):
            self.bot.edit_message_text.side_effect = BadRequest("Message is not modified")
            await self.voting.statement_tick(self.bot, lambda: True)
        self.assertEqual(self.bot.edit_message_text.call_args, original_edit)
        self.assertIsNone(self.statement_row()["card_text"])
        self.assertEqual(len(self.calls), 1)
        self.restart_statement()
        await self.voting.statement_tick(self.bot, lambda: True)
        self.assertEqual(self.bot.edit_message_text.await_count, 2)

    async def test_statement_terminal_cards_do_not_claim_publication(self):
        await self.statement_prompt()
        await self.voting.statement(self.update, self.context)
        for status in ("failed", "uncertain"):
            with sqlite3.connect(self.voting.database) as db:
                db.execute("UPDATE statement_prompts SET state='pending',retry_at=0")
            action = {"ghost_post_id": POST, "status": status}
            self.request.side_effect = None
            self.request.return_value = {"feedback": {"label": "like", "event_id": 9},
                "event_id": 9, "replayed": False, "action": action}
            await self.voting.statement_tick(self.bot, lambda: True)
            kwargs = self.bot.edit_message_text.call_args.kwargs
            self.assertEqual(kwargs["text"], plugin.action_text(action))
            self.assertIsNone(kwargs["reply_markup"])
            self.assertNotIn(PUBLISHED["url"], kwargs["text"])
        with sqlite3.connect(self.voting.database) as db:
            db.execute("UPDATE statement_prompts SET state='pending',retry_at=0")
        self.request.side_effect = plugin.BackendRejected(409, "post_not_draft")
        await self.voting.statement_tick(self.bot, lambda: True)
        self.assertIn("لم تعد الموافقة متاحة", self.bot.edit_message_text.call_args.kwargs["text"])
        self.assertEqual(self.bot.edit_message_text.await_count, 3)

    async def test_statement_exact_prompt_human_bot_chat_and_new_message_only(self):
        await self.statement_prompt()
        original = copy.deepcopy(self.reply)
        for target, key, value in ((self.reply.from_user, "id", 999),
                (self.reply.from_user, "is_bot", True), (self.reply.chat, "id", -1),
                (self.reply.reply_to_message, "message_id", 51),
                (self.reply.reply_to_message.from_user, "id", 111),
                (self.reply.reply_to_message.from_user, "is_bot", False),
                (self.reply.reply_to_message.chat, "id", -1),
                (self.reply, "edit_date", "edited"), (self.reply, "sender_chat", NS(id=1))):
            old = getattr(target, key)
            setattr(target, key, value)
            self.assertIsNone(self.voting.statement_prompt(self.reply, self.bot.id))
            await self.voting.statement(self.update, self.context)
            self.assertEqual(self.statement_row()["state"], "open")
            setattr(target, key, old)
        self.reply.reply_to_message = None
        self.reply.text = "#source https://example.org/new"
        self.assertIsNone(self.voting.statement_prompt(self.reply, self.bot.id))
        self.assertEqual(plugin.source_urls(self.reply), ["https://example.org/new"])
        self.reply.reply_to_message = original.reply_to_message
        self.bot.get_chat_member.return_value = NS(status="left")
        await self.voting.statement(self.update, self.context)
        self.assertEqual(self.statement_row()["state"], "open")

    async def test_statement_validation_cancel_and_closed_prompt(self):
        await self.statement_prompt()
        for text in (None, "  \n ", "x" * 501):
            self.reply.text = text
            await self.voting.statement(self.update, self.context)
            self.assertEqual(self.statement_row()["state"], "open")
        self.reply.text = " /cancel "
        await self.voting.statement(self.update, self.context)
        self.restart_statement()
        self.reply.text = "valid later"
        await self.voting.statement(self.update, self.context)
        await self.voting.statement_tick(self.bot, lambda: True)
        self.assertEqual(self.statement_row()["state"], "cancelled")
        self.request.assert_not_awaited()

    async def test_statement_prompt_send_uncertainty_never_submits_or_duplicates(self):
        markup = await self.issue()
        self.query.data = markup.inline_keyboard[0][2].callback_data
        self.message.reply_text.side_effect = [TimeoutError("lost prompt"), self.sent]
        with patch.dict(sys.modules, telegram_modules()):
            await self.voting.callback(self.update, self.context)
            self.assertEqual(self.statement_row()["state"], "opening")
            self.assertIsNone(self.statement_row()["prompt"])
            self.restart_statement()
            self.message.reply_text.reset_mock()
            await self.voting.callback(self.update, self.context)
            self.message.reply_text.assert_not_awaited()
            await self.voting.statement_tick(self.bot, lambda: True)
        self.request.assert_not_awaited()

    async def test_statement_transport_retry_restart_preserves_frozen_request(self):
        await self.statement_prompt()
        self.reply.text = " " + "س" * 500 + " "
        await self.voting.statement(self.update, self.context)
        original_request = self.request.side_effect
        self.request.side_effect = ConnectionError("lost response")
        await self.voting.statement_tick(self.bot, lambda: True)
        first_payload = copy.deepcopy(self.request.call_args.args[2])
        self.assertEqual(len(first_payload["statement"]), 500)
        self.reply.text = "/cancel"
        await self.voting.statement(self.update, self.context)
        self.assertEqual(self.statement_row()["state"], "pending")
        self.reply.text, self.reply.message_id = "changed", 70
        await self.voting.statement(self.update, self.context)
        self.restart_statement()
        self.request.side_effect = original_request
        with sqlite3.connect(self.voting.database) as db:
            db.execute("UPDATE statement_prompts SET retry_at=0")
        await self.voting.statement_tick(self.bot, lambda: True)
        self.assertEqual(self.request.call_args.args[2], first_payload)
        self.assertEqual(self.statement_row()["state"], "done")

    async def test_statement_stale_or_uncertain_result_never_reopens_prompt(self):
        await self.statement_prompt()
        await self.voting.statement(self.update, self.context)
        for outcome in (plugin.BackendRejected(409, "post_not_draft"),
                        {"feedback": {"label": "like", "event_id": 9}, "event_id": 9, "replayed": True,
                         "action": {"ghost_post_id": POST, "status": "uncertain"}},
                        {"feedback": {"label": "like", "event_id": 9}, "event_id": 9, "replayed": True,
                         "action": {"ghost_post_id": POST, "status": "failed"}}):
            with sqlite3.connect(self.voting.database) as db:
                db.execute("UPDATE statement_prompts SET state='pending',retry_at=0")
            self.request.side_effect = outcome if isinstance(outcome, Exception) else None
            self.request.return_value = outcome
            await self.voting.statement_tick(self.bot, lambda: True)
            self.assertEqual(self.statement_row()["state"], "done")
            self.reply.text = "replacement"
            await self.voting.statement(self.update, self.context)
            self.assertEqual(self.statement_row()["statement"], "بيان الخبراء")
            self.request.reset_mock()
            self.restart_statement()
            await self.voting.statement_tick(self.bot, lambda: True)
            self.request.assert_not_awaited()

    async def test_statement_real_ptb_dispatch_leaves_unrelated_sources_and_commands(self):
        try:
            from telegram import ForceReply, Update, User
            from telegram.ext import Application, MessageHandler, filters
        except ImportError:
            self.skipTest("Native PTB check requires python-telegram-bot")
        await self.statement_prompt()
        constants = ModuleType("hermes_constants")
        constants.get_hermes_home = lambda: Path(self.temp.name)

        def spawn(coro, **kwargs):
            coro.close()
            return NS(done=lambda: False)

        ctx = NS(profile_name="seha-bot", register_tool=unittest.mock.Mock(),
                 register_platform_handler=unittest.mock.Mock(), spawn_task=spawn)
        with patch.dict(sys.modules, {"hermes_constants": constants}), patch.dict(os.environ,
                {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "offline-token"}, clear=True):
            plugin.register(ctx)
        app = Application.builder().token("987:offline").build()
        app.bot._bot_user = User(987, "Offline", True, username="SmokeBot")
        factory = ctx.register_platform_handler.call_args.args[1]
        factory(app, NS(is_connected=False))
        catchall = MessageHandler(filters.ALL, AsyncMock())
        app.add_handler(catchall)
        statement, source = app.handlers[0][3], app.handlers[0][5]
        voting = statement.callback.__self__

        def event(text="a", actor=321, prompt=50, bot=987, chat=plugin.CHAT_ID, edited=False):
            message = {"message_id": 60, "date": 1, "chat": {"id": chat, "type": "group"},
                       "from": {"id": actor, "first_name": "Human", "is_bot": False}, "text": text}
            if prompt is not None:
                message["reply_to_message"] = {"message_id": prompt, "date": 1,
                    "chat": message["chat"], "from": {"id": bot, "first_name": "Bot", "is_bot": True}}
            if text.startswith("/"):
                message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text)}]
            return Update.de_json({"update_id": 1, "edited_message" if edited else "message": message}, app.bot)

        def first(update):
            return next(handler for handler in app.handlers[0] if handler.check_update(update))

        self.assertIs(first(event()), statement)
        self.assertIs(first(event("/cancel@SmokeBot")), statement)
        for update in (event(actor=999), event(prompt=51), event(bot=111), event(chat=-1), event(edited=True),
                       event("/cancel", prompt=None)):
            self.assertIs(first(update), catchall)
        self.assertIs(first(event("#source https://example.org/new", prompt=None)), source)
        self.assertIs(first(event("#source https://example.org/new", prompt=51)), source)
        with patch.object(type(app.bot), "get_chat_member", AsyncMock(return_value=NS(status="member"))), \
                patch.object(type(app.bot), "send_message", AsyncMock()):
            await statement.callback(event("/cancel@SmokeBot"), NS(bot=app.bot))
        self.assertEqual(self.statement_row()["state"], "cancelled")
        # The real SDK serializes the prompt keyboard as ForceReply, not inline markup.
        self.query.id = "second-click"
        self.message.reply_text.reset_mock()
        await voting.open_statement(self.query, self.context, POST)
        markup = self.message.reply_text.call_args.kwargs["reply_markup"]
        self.assertIsInstance(markup, ForceReply)
        self.assertTrue(markup.to_dict()["force_reply"])

    async def test_command_default_count_bounds_and_plain_rendering(self):
        for args, expected in (([], 5), (["20"], 20), (["1"], 1)):
            self.context.args = args
            await self.voting.command(self.update, self.context)
            self.assertIn(("GET", f"/api/telegram/drafts?limit={expected}", None), self.calls)
            self.assertIsNone(self.message.reply_text.call_args.kwargs["parse_mode"])
            self.assertTrue(self.message.reply_text.call_args.kwargs["disable_web_page_preview"])
        for args in (["0"], ["21"], ["-1"], ["x"], ["5", "6"]):
            self.context.args = args
            self.request.reset_mock()
            await self.voting.command(self.update, self.context)
            self.request.assert_not_awaited()

    async def test_locked_cards_render_terminal_without_binding_or_buttons(self):
        for status in ("published", "deleted", "uncertain", "failed"):
            with self.subTest(status=status):
                outcome = PUBLISHED.copy() if status == "published" else {
                    "ghost_post_id": POST, "status": status}
                self.item["action"] = outcome
                await self.voting.command(self.update, self.context)
                self.assertEqual(self.message.reply_text.call_args.args[0], plugin.action_text(outcome))
                self.sent.edit_reply_markup.assert_not_awaited()
                with sqlite3.connect(self.voting.database) as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM cards").fetchone()[0], 0)

    async def test_command_and_callback_fail_closed_for_chat_and_actor(self):
        await self.issue()
        for change, restore in (
            (lambda: setattr(self.message.chat, "id", -12), lambda: setattr(self.message.chat, "id", plugin.CHAT_ID)),
            (lambda: setattr(self.actor, "is_bot", True), lambda: setattr(self.actor, "is_bot", False)),
            (lambda: setattr(self.actor, "id", 1087968824), lambda: setattr(self.actor, "id", 321)),
            (lambda: setattr(self.actor, "id", 0), lambda: setattr(self.actor, "id", 321)),
            (lambda: setattr(self.message, "sender_chat", NS(id=1)), lambda: setattr(self.message, "sender_chat", None)),
            (lambda: setattr(self.query, "from_user", None), lambda: setattr(self.query, "from_user", self.actor)),
        ):
            change()
            await self.voting.callback(self.update, self.context)
            self.request.assert_not_awaited()
            restore()
        self.update.callback_query = None
        self.update.effective_user = None
        await self.voting.command(self.update, self.context)
        self.request.assert_not_awaited()
        self.query.answer.assert_awaited()

    async def test_membership_each_click_and_membership_failure(self):
        await self.issue()
        for status in ("left", "kicked", "restricted"):
            self.bot.get_chat_member.return_value = NS(status=status, is_member=False)
            await self.voting.callback(self.update, self.context)
            self.request.assert_not_awaited()
        self.bot.get_chat_member.side_effect = RuntimeError("private bot token")
        await self.voting.callback(self.update, self.context)
        self.request.assert_not_awaited()
        self.bot.get_chat_member.side_effect = None
        for status in ("member", "administrator", "creator", "restricted"):
            self.bot.get_chat_member.return_value = NS(status=status, is_member=True)
            await self.voting.callback(self.update, self.context)
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 4)

    async def test_command_requires_authorized_chat_and_current_human_member(self):
        self.message.chat.id = -99
        await self.voting.command(self.update, self.context)
        self.bot.get_chat_member.assert_not_awaited()
        self.message.chat.id = plugin.CHAT_ID
        for actor in (NS(id=5, is_bot=True), NS(id=777000, is_bot=False), None):
            self.update.effective_user = actor
            await self.voting.command(self.update, self.context)
        self.update.effective_user = self.actor
        self.bot.get_chat_member.return_value = NS(status="left")
        await self.voting.command(self.update, self.context)
        self.bot.get_chat_member.side_effect = TimeoutError("private")
        await self.voting.command(self.update, self.context)
        self.request.assert_not_awaited()
        self.message.reply_text.assert_not_awaited()

    async def test_unknown_nonce_copied_message_and_forged_target(self):
        await self.issue()
        original = self.query.data
        for data in (f"seha_vote:{'b' * 24}:like", f"seha_vote:{POST}:like:else", original + ":" + POST,
                     original.rsplit(":", 1)[0] + ":publish:" + POST):
            self.query.data = data
            await self.voting.callback(self.update, self.context)
        self.query.data = original
        self.message.message_id = 99
        await self.voting.callback(self.update, self.context)
        self.message.message_id = 11
        self.message.from_user.id = 222
        await self.voting.callback(self.update, self.context)
        self.request.assert_not_awaited()

    async def test_ack_first_timeout_retry_reuses_entire_callback_identity(self):
        await self.issue()
        saved_request = self.request.side_effect
        attempts = []

        async def flaky(method, path, payload=None):
            self.query.answer.assert_awaited_once()
            if method == "POST":
                attempts.append(copy.deepcopy(payload))
                if len(attempts) == 1:
                    raise TimeoutError("Bearer secret")
            return await saved_request(method, path, payload)

        self.request.side_effect = flaky
        await self.voting.callback(self.update, self.context)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        self.assertEqual(attempts[0], {"label": "like", "telegram_user_id": 321,
                                     "telegram_chat_id": plugin.CHAT_ID, "callback_id": "callback-1", "message_id": 11})
        self.assertIn(PUBLISHED["url"], self.query.edit_message_text.call_args.args[0])
        self.message.reply_text.assert_not_awaited()

    async def test_duplicate_callback_passes_same_id_and_displays_terminal_action(self):
        await self.issue()
        saved_request = self.request.side_effect

        async def replay(method, path, payload=None):
            if method == "POST":
                self.calls.append((method, path, copy.deepcopy(payload)))
                return {"feedback": {"label": "ignore", "event_id": 12}, "event_id": 9, "replayed": True,
                        "action": PUBLISHED.copy()}
            result = await saved_request(method, path, payload)
            result["feedback"] = {"label": "ignore", "event_id": 12}
            return result

        self.request.side_effect = replay
        for _ in range(2):
            await self.voting.callback(self.update, self.context)
        posts = [payload for method, _, payload in self.calls if method == "POST"]
        self.assertEqual(posts[0], posts[1])
        self.assertEqual(self.request.await_count, 2)
        self.assertEqual(self.query.edit_message_text.call_args.args[0], "تم النشر\n\n" + PUBLISHED["url"])
        self.assertIsNone(self.query.edit_message_text.call_args.kwargs["reply_markup"])

    async def test_save_failure_and_exhausted_timeout_never_claim_success(self):
        await self.issue()
        for error, attempts in ((TimeoutError("Bearer secret"), 2), (ValueError("secret token"), 1)):
            self.request.reset_mock()
            self.request.side_effect = error
            self.message.reply_text.reset_mock()
            await self.voting.callback(self.update, self.context)
            self.assertEqual(self.request.await_count, attempts)
            self.query.edit_message_text.assert_not_awaited()
            self.assertEqual(self.message.reply_text.call_args.args[0], plugin.FAILURE)
            self.assertNotIn("secret", self.message.reply_text.call_args.args[0])

    async def test_no_longer_draft_clears_card_only_for_specific_conflict(self):
        await self.issue()
        for status, code in ((409, None), (409, "other_conflict"), (503, "post_not_draft"),
                             (409, "post_not_draft")):
            self.request.side_effect = plugin.BackendRejected(status, code)
            self.query.edit_message_text.reset_mock()
            self.message.reply_text.reset_mock()
            await self.voting.callback(self.update, self.context)
            if (status, code) == (409, "post_not_draft"):
                self.query.edit_message_text.assert_awaited_once_with(
                    "لم يعد المقال مسودة.", reply_markup=None, parse_mode=None, disable_web_page_preview=True)
                self.message.reply_text.assert_not_awaited()
            else:
                self.query.edit_message_text.assert_not_awaited()
                self.assertEqual(self.message.reply_text.call_args.args[0], plugin.FAILURE)

    async def test_malformed_save_response_is_not_acknowledged_or_retried(self):
        await self.issue()
        self.request.side_effect = None
        valid = {"feedback": {"label": "like", "event_id": 9}, "event_id": 9, "replayed": False,
                 "action": PUBLISHED.copy()}
        responses = [None, [], {}, dict(valid, extra=True)]
        responses += [{k: v for k, v in valid.items() if k != missing} for missing in valid]
        responses += [dict(valid, event_id=value) for value in (True, None, 0, "9")]
        responses += [dict(valid, replayed=value) for value in (None, 1, "true")]
        responses += [dict(valid, feedback=value) for value in (
            {"label": None, "event_id": None}, {"label": "clear", "event_id": 1},
            {"label": "like", "event_id": True})]
        actions = [None, [], {}, dict(PUBLISHED, extra=True)]
        actions += [{k: v for k, v in PUBLISHED.items() if k != missing} for missing in PUBLISHED]
        actions += [dict(PUBLISHED, ghost_post_id=value) for value in ("b" * 24, None, True)]
        actions += [dict(PUBLISHED, status=value) for value in ("draft", None, True)]
        actions += [dict(PUBLISHED, url=value) for value in (
            None, True, "/news/", "javascript:alert(1)", "https://user:pass@example.org/news/",
            "https://example.org:bad/", "https://example.org/\nnews/", "https://example.org\\@evil.org")]
        actions += [dict(PUBLISHED, status="deleted"),
                    {"ghost_post_id": POST, "status": "failed", "url": "javascript:evil()"}]
        responses += [dict(valid, action=value) for value in actions]
        for response in responses:
            self.request.reset_mock()
            self.request.return_value = response
            await self.voting.callback(self.update, self.context)
            self.request.assert_awaited_once()
            self.assertEqual(self.message.reply_text.call_args.args[0], plugin.FAILURE)
            self.query.edit_message_text.assert_not_awaited()

    async def test_edit_failure_does_not_repeat_saved_write(self):
        await self.issue()
        self.query.edit_message_text.side_effect = RuntimeError("expired bot token")
        await self.voting.callback(self.update, self.context)
        self.assertEqual([method for method, _, _ in self.calls], ["POST"])
        self.assertIn("تم النشر", self.message.reply_text.call_args.args[0])
        self.assertIn(PUBLISHED["url"], self.message.reply_text.call_args.args[0])
        self.assertNotIn("expired", self.message.reply_text.call_args.args[0])

    async def test_vote_success_never_reads_unavailable_draft(self):
        await self.issue()
        saved_request = self.request.side_effect

        async def unreadable(method, path, payload=None):
            if method == "GET":
                raise TimeoutError()
            return await saved_request(method, path, payload)

        self.request.side_effect = unreadable
        await self.voting.callback(self.update, self.context)
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)
        self.request.assert_awaited_once()
        self.assertIn(PUBLISHED["url"], self.query.edit_message_text.call_args.args[0])
        self.message.reply_text.assert_not_awaited()

    async def test_ignore_permanently_deletes_and_removes_buttons(self):
        markup = await self.issue()
        self.query.data = markup.inline_keyboard[0][1].callback_data
        await self.voting.callback(self.update, self.context)
        self.request.assert_awaited_once_with("POST", f"/api/telegram/posts/{POST}/feedback", {
            "label": "ignore", "telegram_user_id": 321, "telegram_chat_id": plugin.CHAT_ID,
            "callback_id": "callback-1", "message_id": 11})
        self.query.edit_message_text.assert_awaited_once_with(
            "تم حذف المقال نهائياً.", reply_markup=None, parse_mode=None, disable_web_page_preview=True)
        self.message.reply_text.assert_not_awaited()

    async def test_failed_uncertain_actions_are_terminal_without_success_or_resend(self):
        await self.issue()
        self.request.side_effect = None
        for status, phrase in (("failed", "تعذّر تنفيذ"), ("uncertain", "غير مؤكدة")):
            for edit_error in (None, TimeoutError("secret")):
                self.request.reset_mock()
                self.query.edit_message_text.side_effect = edit_error
                self.message.reply_text.reset_mock()
                self.request.return_value = {
                    "feedback": {"label": "like", "event_id": 9}, "event_id": 9, "replayed": False,
                    "action": {"ghost_post_id": POST, "status": status}}
                await self.voting.callback(self.update, self.context)
                self.request.assert_awaited_once()
                text = (self.message.reply_text.call_args.args[0] if edit_error else
                        self.query.edit_message_text.call_args.args[0])
                self.assertIn(phrase, text)
                self.assertIn("لا تُعِد إرسال الطلب", text)
                for misleading in ("تم النشر", "تم حذف", "حُفظ التصويت", "secret"):
                    self.assertNotIn(misleading, text)
                self.assertIsNone(self.query.edit_message_text.call_args.kwargs["reply_markup"])

    async def test_legacy_clear_refresh_are_ignored_after_restart(self):
        markup = await self.issue()
        self.voting = plugin.Voting(self.temp.name, "https://seharadar.com", self.request, Button, Markup)
        for action in ("clear", "refresh"):
            self.query.data = markup.inline_keyboard[0][0].callback_data.rsplit(":", 1)[0] + ":" + action
            await self.voting.callback(self.update, self.context)
        self.request.assert_not_awaited()
        self.query.edit_message_text.assert_not_awaited()
        self.message.reply_text.assert_not_awaited()

    async def test_publish_bound_card_survives_restart_and_removes_buttons(self):
        markup = await self.issue()
        self.voting = plugin.Voting(self.temp.name, "https://seharadar.com", self.request, Button, Markup)
        self.query.data = markup.inline_keyboard[0][0].callback_data.rsplit(":", 1)[0] + ":publish"
        await self.voting.callback(self.update, self.context)
        self.request.assert_awaited_once_with("POST", f"/api/telegram/posts/{POST}/publish", {
            "telegram_user_id": 321, "telegram_chat_id": plugin.CHAT_ID,
            "callback_id": "callback-1", "message_id": 11})
        self.query.edit_message_text.assert_awaited_once_with(
            "تم النشر\n\n" + PUBLISHED["url"], reply_markup=None,
            parse_mode=None, disable_web_page_preview=True)
        self.assertEqual(self.item["feedback"], ITEM["feedback"])

    async def test_publish_uses_current_human_membership_and_card_binding(self):
        markup = await self.issue()
        self.query.data = markup.inline_keyboard[0][0].callback_data.rsplit(":", 1)[0] + ":publish"
        original = self.query.data
        for change, restore in (
            (lambda: setattr(self.message.chat, "id", -99), lambda: setattr(self.message.chat, "id", plugin.CHAT_ID)),
            (lambda: setattr(self.actor, "is_bot", True), lambda: setattr(self.actor, "is_bot", False)),
            (lambda: setattr(self.actor, "id", 777000), lambda: setattr(self.actor, "id", 321)),
            (lambda: setattr(self.message, "sender_chat", NS(id=1)), lambda: setattr(self.message, "sender_chat", None)),
            (lambda: setattr(self.message, "message_id", 99), lambda: setattr(self.message, "message_id", 11)),
            (lambda: setattr(self.message.from_user, "id", 222), lambda: setattr(self.message.from_user, "id", 987)),
            (lambda: setattr(self.query, "data", f"seha_vote:{'b' * 24}:publish"), lambda: setattr(self.query, "data", original)),
        ):
            change()
            await self.voting.callback(self.update, self.context)
            self.request.assert_not_awaited()
            restore()
        for status in ("left", "kicked", "restricted"):
            self.bot.get_chat_member.return_value = NS(status=status, is_member=False)
            await self.voting.callback(self.update, self.context)
            self.request.assert_not_awaited()
        self.bot.get_chat_member.side_effect = TimeoutError("secret")
        await self.voting.callback(self.update, self.context)
        self.request.assert_not_awaited()
        self.bot.get_chat_member.side_effect = None
        self.actor.id = 654  # Any current human member, not only the card requester.
        for status in ("member", "administrator", "creator", "restricted"):
            self.request.reset_mock()
            self.bot.get_chat_member.return_value = NS(status=status, is_member=True)
            await self.voting.callback(self.update, self.context)
            self.request.assert_awaited_once()
            self.assertEqual(self.request.call_args.args[2]["telegram_user_id"], 654)

    async def test_publish_transport_retry_reuses_payload_and_acks_first(self):
        markup = await self.issue()
        self.query.data = markup.inline_keyboard[0][0].callback_data.rsplit(":", 1)[0] + ":publish"
        attempts = []

        async def flaky(method, path, payload=None):
            self.query.answer.assert_awaited_once()
            attempts.append(copy.deepcopy(payload))
            if len(attempts) == 1:
                raise ConnectionError("secret")
            return PUBLISHED.copy()

        self.request.side_effect = flaky
        await self.voting.callback(self.update, self.context)
        self.assertEqual(self.request.await_count, 2)
        self.assertEqual(attempts, [{"telegram_user_id": 321, "telegram_chat_id": plugin.CHAT_ID,
                                     "callback_id": "callback-1", "message_id": 11}] * 2)
        self.assertIn("تم النشر", self.query.edit_message_text.call_args.args[0])

    async def test_publish_failures_do_not_claim_success_or_retry_rejections(self):
        markup = await self.issue()
        self.query.data = markup.inline_keyboard[0][0].callback_data.rsplit(":", 1)[0] + ":publish"
        for error, attempts in ((TimeoutError("secret"), 2), (ConnectionError("secret"), 2),
                                (ValueError("secret"), 1)):
            self.request.reset_mock()
            self.request.side_effect = error
            await self.voting.callback(self.update, self.context)
            self.assertEqual(self.request.await_count, attempts)
            self.query.edit_message_text.assert_not_awaited()
            self.assertEqual(self.message.reply_text.call_args.args[0], plugin.PUBLISH_FAILURE)
            self.assertNotIn("تم النشر", self.message.reply_text.call_args.args[0])
            self.assertNotIn("secret", self.message.reply_text.call_args.args[0])

    async def test_publish_validates_exact_response_before_success(self):
        markup = await self.issue()
        self.query.data = markup.inline_keyboard[0][0].callback_data.rsplit(":", 1)[0] + ":publish"
        self.request.side_effect = None
        responses = [None, [], {}, dict(PUBLISHED, extra=True)]
        responses += [{k: v for k, v in PUBLISHED.items() if k != missing} for missing in PUBLISHED]
        responses += [dict(PUBLISHED, ghost_post_id=value) for value in ("b" * 24, POST.upper(), None, True)]
        responses += [dict(PUBLISHED, status=value) for value in ("draft", "scheduled", None, True)]
        responses += [dict(PUBLISHED, url=value) for value in (
            None, True, "/public-news/", "javascript:alert(1)", "https://user:pass@example.org/news/",
            "https://example.org:bad/news/", "https://example.org/\nnews/", "https://example.org\\@evil.org")]
        for response in responses:
            with self.subTest(response=response):
                self.request.reset_mock()
                self.request.return_value = response
                await self.voting.callback(self.update, self.context)
                self.request.assert_awaited_once()
                self.query.edit_message_text.assert_not_awaited()
                self.assertEqual(self.message.reply_text.call_args.args[0], plugin.PUBLISH_FAILURE)

    async def test_publish_render_failure_never_repeats_write(self):
        markup = await self.issue()
        self.query.data = markup.inline_keyboard[0][0].callback_data.rsplit(":", 1)[0] + ":publish"
        self.query.edit_message_text.side_effect = TimeoutError("secret")
        await self.voting.callback(self.update, self.context)
        self.request.assert_awaited_once()
        text = self.message.reply_text.call_args.args[0]
        self.assertIn("تم النشر", text)
        self.assertIn(PUBLISHED["url"], text)
        self.assertNotIn("secret", text)

    async def test_malformed_responses_and_unsafe_source_fail_closed(self):
        for key, value in (("source_url", "javascript:alert(1)"), ("ghost_post_id", "../../secret"),
                           ("story_id", True), ("feedback", {"label": "like", "event_id": None}),
                           ("html", None)):
            item = copy.deepcopy(ITEM)
            item[key] = value
            self.request.side_effect = None
            self.request.return_value = {"drafts": [item]}
            await self.voting.command(self.update, self.context)
            self.assertEqual(self.message.reply_text.call_args.args[0], "تعذّر عرض المسودات. حاول مجدداً.")
            self.sent.edit_reply_markup.assert_not_awaited()
        text = self.voting.card(dict(ITEM, html="<p>" + "ن" * 10000 + "</p>"))
        self.assertLess(len(text), 4096)


class RegistrationTests(unittest.TestCase):
    def test_draft_action_validation_and_historical_compatibility(self):
        old = {key: value for key, value in ITEM.items() if key != "action"}
        self.assertEqual(plugin.draft(old), old)
        self.assertEqual(plugin.draft(ITEM), ITEM)
        for status in ("published", "deleted", "uncertain", "failed"):
            outcome = PUBLISHED.copy() if status == "published" else {
                "ghost_post_id": POST, "status": status}
            item = dict(ITEM, action=outcome)
            self.assertEqual(plugin.draft(item, POST), item)
        for outcome in (False, [], {}, dict(PUBLISHED, ghost_post_id="b" * 24),
                        dict(PUBLISHED, extra=True), dict(PUBLISHED, status="draft"),
                        {"ghost_post_id": POST, "status": "published"},
                        dict(PUBLISHED, status="deleted"), dict(PUBLISHED, url="javascript:evil()")):
            with self.subTest(outcome=outcome), self.assertRaises(ValueError):
                plugin.draft(dict(ITEM, action=outcome))
        with self.assertRaises(ValueError):
            plugin.draft(dict(ITEM, extra=True))

    def test_only_action_posts_use_long_timeout(self):
        api = plugin.API("https://seharadar.com", "dedicated-test-token")
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = b'{}'
        opener = unittest.mock.Mock()
        opener.open.return_value = response
        with patch.object(plugin, "build_opener", return_value=opener):
            for method, path, timeout in (
                ("POST", f"/api/telegram/posts/{POST}/feedback", 180),
                ("POST", f"/api/telegram/posts/{POST}/publish", 180),
                ("GET", f"/api/telegram/posts/{POST}/feedback", 8),
                ("GET", "/api/telegram/drafts?limit=5", 8),
                ("GET", "/api/telegram/announcements", 8),
                ("POST", f"/api/telegram/announcements/{POST}/claim", 8),
                ("POST", f"/api/telegram/announcements/{POST}/receipt", 8),
            ):
                with self.subTest(method=method, path=path):
                    api.request(method, path, {} if method == "POST" else None)
                    self.assertEqual(opener.open.call_args.kwargs, {"timeout": timeout})

    def test_native_factory_scoped_sdk_lazy_and_other_platforms_preserved(self):
        with tempfile.TemporaryDirectory() as home:
            constants = ModuleType("hermes_constants")
            constants.get_hermes_home = lambda: Path(home)
            def spawn(coro, **kwargs):
                coro.close()
                return NS(done=lambda: False)

            ctx = NS(profile_name="seha-bot", register_platform_handler=unittest.mock.Mock(),
                     register_tool=unittest.mock.Mock(), spawn_task=unittest.mock.Mock(side_effect=spawn))
            env = {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "dedicated-test-token"}
            with patch.dict(sys.modules, {"hermes_constants": constants, "telegram": None, "telegram.ext": None}), patch.dict(os.environ, env, clear=True):
                plugin.register(ctx)
            ctx.register_platform_handler.assert_called_once()
            platform, factory = ctx.register_platform_handler.call_args.args
            self.assertEqual(platform, "telegram")
            app = NS(add_handler=unittest.mock.Mock())
            with patch.dict(sys.modules, telegram_modules()):
                factory(app, object())
            handlers = [call.args[0] for call in app.add_handler.call_args_list]
            self.assertEqual(handlers[0].args[0], "votes")
            self.assertEqual(handlers[1].args[0], "stats")
            self.assertEqual(handlers[2].kwargs, {"pattern": r"^seha_vote:"})
            self.assertEqual(app.add_handler.call_count, 6)
            self.assertEqual(handlers[3].args[1].__name__, "statement")
            self.assertEqual(handlers[4].args[1].__name__, "image")
            self.assertEqual(handlers[5].args[0].label, ("and", "new-message", ("or",
                ("text", plugin.SOURCE_PATTERN), ("caption", plugin.SOURCE_PATTERN))))
            self.assertEqual(handlers[5].args[1].__name__, "source")
            ctx.spawn_task.assert_called_once()
            self.assertEqual(ctx.spawn_task.call_args.kwargs, {"name": "seha-draft-announcements"})
            ctx.register_tool.assert_called_once()

    def test_register_reads_telegram_settings_from_the_profile_secret_scope(self):
        with tempfile.TemporaryDirectory() as home:
            constants = ModuleType("hermes_constants")
            constants.get_hermes_home = lambda: Path(home)
            scope = ModuleType("agent.secret_scope")
            values = {
                "EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "dedicated-test-token",
                "EPINEWS_TELEGRAM_FEEDBACK_URL": "https://seharadar.com",
                "EPINEWS_TELEGRAM_CHAT_ID": str(plugin.CHAT_ID),
            }
            scope.get_secret = unittest.mock.Mock(side_effect=lambda key, default=None: values.get(key, default))
            agent = ModuleType("agent")
            agent.__path__ = []
            ctx = NS(profile_name="seha-bot", register_platform_handler=unittest.mock.Mock(),
                     register_tool=unittest.mock.Mock())
            with patch.dict(os.environ, {}, clear=True), patch.dict(
                    sys.modules, {"agent": agent, "agent.secret_scope": scope, "hermes_constants": constants}):
                plugin.register(ctx)
            self.assertEqual(scope.get_secret.call_args_list, [
                unittest.mock.call("EPINEWS_TELEGRAM_FEEDBACK_URL", "https://seharadar.com"),
                unittest.mock.call("EPINEWS_TELEGRAM_CHAT_ID", str(plugin.CHAT_ID)),
                unittest.mock.call("EPINEWS_TELEGRAM_FEEDBACK_TOKEN", ""),
            ])
            ctx.register_platform_handler.assert_called_once()

    def test_stats_command_is_member_scoped_plain_and_read_only(self):
        asyncio.run(self._test_stats_command_is_member_scoped_plain_and_read_only())

    async def _test_stats_command_is_member_scoped_plain_and_read_only(self):
        allowed = AsyncMock(return_value=True)
        text = ("Seha stats — past 6 hours\n"
                "These counts come from a read-only query of Fayaalink’s production database.")
        reader = unittest.mock.Mock(return_value=text)
        stats = plugin.Stats(allowed, reader)
        message = NS(reply_text=AsyncMock())
        update = NS(effective_message=message)
        context = NS(args=[])
        await stats.command(update, context)
        allowed.assert_awaited_once_with(update, context)
        reader.assert_called_once_with()
        self.assertEqual(message.reply_text.call_args.args[0], text)
        self.assertEqual(message.reply_text.call_args.kwargs,
                         {"parse_mode": None, "disable_web_page_preview": True})

    def test_stats_command_rejects_arguments_and_hides_failures(self):
        asyncio.run(self._test_stats_command_rejects_arguments_and_hides_failures())

    async def _test_stats_command_rejects_arguments_and_hides_failures(self):
        allowed = AsyncMock(return_value=True)
        reader = unittest.mock.Mock(side_effect=RuntimeError("private failure"))
        stats = plugin.Stats(allowed, reader)
        message = NS(reply_text=AsyncMock())
        update = NS(effective_message=message)
        context = NS(args=["extra"])
        await stats.command(update, context)
        reader.assert_not_called()
        self.assertEqual(message.reply_text.call_args.args[0], plugin.STATS_USAGE)
        context.args = []
        message.reply_text.reset_mock()
        await stats.command(update, context)
        self.assertEqual(message.reply_text.call_args.args[0], plugin.STATS_FAILURE)
        self.assertNotIn("private", message.reply_text.call_args.args[0])
        denied = plugin.Stats(AsyncMock(return_value=False), reader)
        message.reply_text.reset_mock()
        await denied.command(update, context)
        message.reply_text.assert_not_awaited()

    def test_production_stats_only_accepts_the_fixed_read_only_summary(self):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "sehastats.sh"
            script.write_text("#!/bin/sh\n", encoding="utf-8")
            text = ("Seha stats — past 6 hours\n"
                    "These counts come from a read-only query of Fayaalink’s production database.\n")
            calls = []

            def run(*args, **kwargs):
                calls.append((args, kwargs))
                return NS(returncode=0, stdout=text)

            self.assertEqual(plugin.production_stats(script, run=run), text.strip())
            self.assertEqual(calls, [((["/bin/sh", str(script)],),
                                      {"capture_output": True, "text": True, "timeout": 90, "check": False})])
            for result in (NS(returncode=1, stdout=text), NS(returncode=0, stdout="untrusted output"),
                           NS(returncode=0, stdout="Seha stats — past 6 hours\n\x00")):
                with self.subTest(result=result), self.assertRaises(ValueError):
                    plugin.production_stats(script, run=lambda *_args, **_kwargs: result)

    def test_url_validation(self):
        for url in ("https://user:pass@example.org", "https://example.org?token=x", "https://example.org/#x",
                    "http://example.org", "file:///tmp/a", "https://example.org/path", "https://example.org:bad",
                    "https://example.org\\@evil.org", "https://example.org\n"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                plugin.safe_url(url, base=True)
        for url in ("https://seharadar.com", "http://localhost:19080", "http://127.0.0.1:19080", "http://[::1]:19080"):
            self.assertEqual(plugin.safe_url(url, base=True), url)

    def test_http_contract_bearer_no_redirect_and_safe_errors(self):
        api = plugin.API("https://seharadar.com", "dedicated-test-token")
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = b'{"drafts":[]}'
        opener = unittest.mock.Mock()
        opener.open.return_value = response
        with patch.object(plugin, "build_opener", return_value=opener) as build:
            self.assertEqual(api.request("GET", "/api/telegram/drafts?limit=5", None), {"drafts": []})
            self.assertIsInstance(build.call_args.args[0], plugin.NoRedirect)
            req = opener.open.call_args.args[0]
            self.assertEqual(req.get_header("Authorization"), "Bearer dedicated-test-token")
            self.assertEqual(req.get_header("User-agent"), "Mozilla/5.0 (compatible; SehaRadarVoting/1.0)")
            self.assertEqual(req.full_url, "https://seharadar.com/api/telegram/drafts?limit=5")
            for error, expected in ((URLError("private secret"), ConnectionError),
                                    (HTTPError(req.full_url, 503, "private secret", {}, None), ValueError)):
                opener.open.side_effect = error
                with self.assertRaises(expected) as raised:
                    api.request("POST", "/api/telegram/posts/" + POST + "/feedback", {"callback_id": "same"})
                self.assertNotIn("secret", str(raised.exception))
            opener.open.side_effect = HTTPError(req.full_url, 409, "private secret",
                                               {"X-EpiNews-Error": "post_not_draft"}, None)
            with self.assertRaises(plugin.BackendRejected) as raised:
                api.request("POST", "/api/telegram/posts/" + POST + "/feedback", {})
            self.assertEqual((raised.exception.status, raised.exception.code), (409, "post_not_draft"))


class AnnouncementTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        modules = patch.dict(sys.modules, telegram_modules())
        modules.start()
        self.addCleanup(modules.stop)
        self.clock = patch.object(plugin.time, "time", return_value=1000)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.pending = {POST: {"state": "pending", "receipts": {}}}
        self.calls = []
        self.request = AsyncMock(side_effect=self.backend)
        self.voting = self.restart()
        self.bot = NS(id=987, send_message=AsyncMock(return_value=NS(message_id=11)),
                      edit_message_reply_markup=AsyncMock())
        self.connected = True

    def restart(self):
        return plugin.Voting(self.temp.name, "https://seharadar.com", self.request, Button, Markup)

    async def backend(self, method, path, payload=None):
        self.calls.append((method, path, copy.deepcopy(payload)))
        if method == "GET":
            return {"posts": [post for post, row in self.pending.items() if row["state"] == "pending"][:20]}
        post, operation = path.split("/")[-2:]
        row = self.pending[post]
        token = payload["token"]
        if operation == "claim":
            if row["state"] == "sending" and row["token"] != token or token in row["receipts"]:
                raise ValueError("Already claimed")
            row.update(state="sending", token=token)
            return {"draft": dict(ITEM, ghost_post_id=post)}
        receipt = (payload["status"], payload["message_id"])
        if token in row["receipts"]:
            self.assertEqual(row["receipts"][token], receipt)
        else:
            self.assertEqual(row["token"], token)
            self.assertEqual(row["state"], "sending")
            row["receipts"][token] = receipt
        state = "pending" if payload["status"] == "failed" else payload["status"]
        row["state"] = state
        return {"status": state}

    async def tick(self):
        await self.voting.announcement_tick(self.bot, lambda: self.connected)

    def row(self, post=POST):
        with sqlite3.connect(self.voting.database) as db:
            db.row_factory = sqlite3.Row
            return dict(db.execute("SELECT * FROM outbound WHERE bot=? AND post=?", (self.bot.id, post)).fetchone())

    async def test_send_binding_buttons_and_restart_without_duplicates(self):
        async def send(**kwargs):
            self.assertEqual(self.row()["state"], "sending")
            self.assertIsNone(kwargs["parse_mode"])
            self.assertTrue(kwargs["disable_web_page_preview"])
            self.assertEqual(kwargs["chat_id"], plugin.CHAT_ID)
            self.assertNotIn("secret script", kwargs["text"])
            return NS(message_id=11)

        async def attach(**kwargs):
            with sqlite3.connect(self.voting.database) as db:
                self.assertEqual(db.execute("SELECT nonce,chat,message,bot,post FROM cards").fetchone(),
                                 (self.row()["token"], plugin.CHAT_ID, 11, self.bot.id, POST))
            self.assertEqual(self.row()["message"], 11)
            self.assertEqual([b.text for row in kwargs["reply_markup"].inline_keyboard for b in row],
                             ["👍 يستحق", "👎 لا يستحق", "يستحق مع تقييم مخاطر"])

        self.bot.send_message.side_effect = send
        self.bot.edit_message_reply_markup.side_effect = attach
        await self.tick()
        self.voting = self.restart()
        await self.tick()
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.row()["state"], "done")
        self.assertEqual(self.pending[POST]["state"], "sent")

    async def test_locked_announcements_never_attach_buttons_even_after_restart(self):
        original = self.backend
        for index, status in enumerate(("published", "deleted", "uncertain", "failed")):
            post = f"{index:024x}"
            self.pending = {post: {"state": "pending", "receipts": {}}}
            outcome = dict(PUBLISHED, ghost_post_id=post) if status == "published" else {
                "ghost_post_id": post, "status": status}

            async def locked(method, path, payload=None):
                result = await original(method, path, payload)
                if path.endswith("/claim"):
                    result["draft"]["action"] = outcome
                if path.endswith("/receipt"):
                    raise TimeoutError("lost receipt")
                return result

            self.request.side_effect = locked
            await self.tick()
            self.assertEqual(self.bot.send_message.call_args.kwargs["text"], plugin.action_text(outcome))
            self.assertEqual(self.row(post)["attached"], 1)
            self.voting = self.restart()
            self.request.side_effect = original
            await self.tick()
            self.assertEqual(self.row(post)["state"], "done")
            self.bot.edit_message_reply_markup.assert_not_awaited()
            with sqlite3.connect(self.voting.database) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM cards").fetchone()[0], 0)

    async def test_lost_claim_response_retries_durable_same_token(self):
        original = self.backend

        async def lost(method, path, payload=None):
            if path.endswith("/claim"):
                self.assertEqual(self.row()["token"], payload["token"])
                await original(method, path, payload)
                raise ConnectionError("private credential")
            return await original(method, path, payload)

        self.request.side_effect = lost
        with self.assertLogs(plugin.log, level="WARNING") as logs:
            await self.tick()
        self.assertNotIn("private", str(logs.output))
        self.bot.send_message.assert_not_awaited()
        token = self.row()["token"]
        self.voting = self.restart()
        self.request.side_effect = original
        await self.tick()
        claims = [payload["token"] for _, path, payload in self.calls if path.endswith("/claim")]
        self.assertEqual(claims, [token, token])
        self.bot.send_message.assert_awaited_once()

    async def test_send_cancellation_is_uncertain_after_restart(self):
        self.bot.send_message.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.tick()
        self.assertEqual(self.row()["state"], "sending")
        self.voting = self.restart()
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.pending[POST]["state"], "uncertain")
        self.assertEqual(self.row()["state"], "done")

    async def test_known_message_keyboard_and_receipt_retry_never_send(self):
        original = self.backend

        async def lost(method, path, payload=None):
            result = await original(method, path, payload)
            if path.endswith("/receipt"):
                raise TimeoutError("secret")
            return result

        self.request.side_effect = lost
        await self.tick()
        self.assertEqual(self.row()["state"], "sent")
        self.assertEqual(self.row()["message"], 11)
        self.voting = self.restart()
        self.request.side_effect = original
        self.bot.edit_message_reply_markup.side_effect = TimeoutError("secret")
        await self.tick()
        self.assertEqual(self.row()["acknowledged"], 1)
        self.voting = self.restart()
        self.bot.edit_message_reply_markup.side_effect = BadRequest("Message is not modified")
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.row()["state"], "done")
        receipts = [payload for _, path, payload in self.calls if path.endswith("/receipt")]
        self.assertEqual(len(receipts), 2)
        self.assertEqual(receipts[0], receipts[1])

    async def test_definitive_failures_backoff_new_token_and_retry_after(self):
        self.pending = {}
        for error, delay in ((BadRequest("secret"), 30), (Forbidden("secret"), 30),
                             (RetryAfter(90), 90), (RetryAfter(timedelta(seconds=120)), 120)):
            with self.subTest(error=type(error).__name__):
                new = f"{len(self.pending):024x}"
                self.pending[new] = {"state": "pending", "receipts": {}}
                self.bot.send_message.side_effect = error
                await self.tick()
                row = self.row(new)
                old_token = next(iter(self.pending[new]["receipts"]))
                self.assertNotEqual(row["token"], old_token)
                self.assertEqual(row["retry_at"], self.now.return_value + delay)
                before = self.bot.send_message.await_count
                await self.tick()
                self.assertEqual(self.bot.send_message.await_count, before)
                self.voting = self.restart()
                self.now.return_value += delay
                self.bot.send_message.side_effect = None
                await self.tick()
                self.assertEqual(self.pending[new]["state"], "sent")

    async def test_ambiguous_failures_never_requeue(self):
        for index, error in enumerate((NetworkError("secret"), TimedOut("secret"),
                                       TimeoutError("secret"), ConnectionError("secret"), RuntimeError("secret"))):
            post = f"{index:024x}"
            self.pending = {post: {"state": "pending", "receipts": {}}}
            self.bot.send_message.side_effect = error
            await self.tick()
            before = self.bot.send_message.await_count
            self.voting = self.restart()
            await self.tick()
            self.assertEqual(self.bot.send_message.await_count, before)
            self.assertEqual(self.pending[post]["state"], "uncertain")

    async def test_failed_receipt_recovers_before_backoff_with_same_token(self):
        original = self.backend

        async def lost(method, path, payload=None):
            result = await original(method, path, payload)
            if path.endswith("/receipt"):
                raise ConnectionError("secret")
            return result

        self.request.side_effect = lost
        self.bot.send_message.side_effect = RetryAfter(100)
        await self.tick()
        token = self.row()["token"]
        self.assertEqual(self.row()["state"], "failed")
        self.assertEqual(self.pending[POST]["state"], "pending")
        self.voting = self.restart()
        self.request.side_effect = original
        await self.tick()  # Recover receipt immediately, but preserve the send backoff.
        self.assertEqual(self.row()["state"], "claiming")
        self.assertNotEqual(self.row()["token"], token)
        receipts = [payload for _, path, payload in self.calls if path.endswith("/receipt")]
        self.assertEqual(receipts, [{"token": token, "status": "failed", "message_id": None}] * 2)
        self.bot.send_message.assert_awaited_once()

    async def test_backlog_drains_and_item_failure_does_not_block_others(self):
        self.pending = {f"{i:024x}": {"state": "pending", "receipts": {}} for i in range(25)}
        original = self.backend

        async def one_failed(method, path, payload=None):
            if path.endswith("0" * 24 + "/claim"):
                raise ConnectionError("secret")
            return await original(method, path, payload)

        self.request.side_effect = one_failed
        await self.tick()
        self.assertEqual(self.bot.send_message.await_count, 19)
        await self.tick()
        self.assertEqual(self.bot.send_message.await_count, 24)
        self.request.side_effect = original
        await self.tick()
        self.assertEqual(self.bot.send_message.await_count, 25)

    async def test_disconnect_after_awaited_claim_and_list_prevents_send(self):
        original = self.backend
        for boundary in ("/announcements", "/claim"):
            async def disconnect(method, path, payload=None):
                result = await original(method, path, payload)
                if path.endswith(boundary):
                    self.connected = False
                return result

            self.request.side_effect = disconnect
            self.connected = True
            await self.tick()
            self.bot.send_message.assert_not_awaited()
        self.request.side_effect = original
        self.connected = True
        await self.tick()
        self.bot.send_message.assert_awaited_once()

    async def test_null_claim_and_invalid_shapes_do_not_send(self):
        self.request.side_effect = None
        for result in ({"posts": [POST], "extra": True}, {"posts": [POST] * 2},
                       {"posts": ["bad"]}, {"posts": [f"{i:024x}" for i in range(21)]}):
            self.request.return_value = result
            with self.assertRaises(ValueError):
                await self.tick()
        self.request.side_effect = [{"posts": [POST]}, {"draft": ITEM, "extra": True}]
        await self.tick()
        self.assertEqual(self.row()["state"], "claiming")
        self.request.side_effect = [{"draft": None}, {"posts": []}]
        await self.tick()
        self.assertEqual(self.row()["state"], "skipped")
        self.bot.send_message.assert_not_awaited()

    async def test_local_state_is_bot_scoped_and_manual_cards_stay_separate(self):
        with sqlite3.connect(self.voting.database) as db:
            db.execute("INSERT INTO cards VALUES (?,?,?,?,?)", ("b" * 24, plugin.CHAT_ID, 99, self.bot.id, POST))
            db.execute("INSERT INTO outbound (bot,chat,post,token,state) VALUES (?,?,?,?,?)",
                       (123, plugin.CHAT_ID, POST, "c" * 24, "sending"))
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        with sqlite3.connect(self.voting.database) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM cards").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT state FROM outbound WHERE bot=123").fetchone()[0], "sending")


class FastTrackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.sdk = patch.dict(sys.modules, telegram_modules())
        self.sdk.start()
        self.addCleanup(self.sdk.stop)
        self.items = {}
        self.calls = []

        async def request(method, path, payload=None):
            self.calls.append((method, path, copy.deepcopy(payload)))
            if method == "POST":
                key = (payload["message_id"], plugin.source_url(payload["url"]))
                job = next((item["job_id"] for item in self.items.values()
                            if item["normalized_url"] == key[1]), len(self.items) + 1)
                self.items.setdefault(key, {"id": len(self.items) + 1, "job_id": job,
                    "story_id": None, "url": payload["url"], "normalized_url": key[1],
                    "status": "pending", "error": None, "publication_url": None})
                return copy.deepcopy(self.items[key])
            message = int(path.rsplit("message_id=", 1)[1])
            return {"items": [copy.deepcopy(item) for (mid, _), item in self.items.items() if mid == message]}

        self.request = AsyncMock(side_effect=request)
        self.voting = plugin.Voting(self.temp.name, "https://seharadar.com", self.request, Button, Markup)
        self.bot = NS(id=987, get_chat_member=AsyncMock(return_value=NS(status="member")),
                      send_message=AsyncMock(return_value=NS(message_id=99)))
        self.message = NS(message_id=17, chat=NS(id=plugin.CHAT_ID), sender_chat=None,
                          text="#source https://example.org/one https://example.org/two", caption=None,
                          entities=[], caption_entities=[], edit_date=None)
        self.actor = NS(id=321, is_bot=False)
        self.update = NS(message=self.message, effective_message=self.message, effective_user=self.actor,
                         callback_query=None)
        self.context = NS(bot=self.bot)

    def rows(self, table):
        with sqlite3.connect(self.voting.database) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM " + table + " ORDER BY rowid")]

    def ready(self):
        with sqlite3.connect(self.voting.database) as db:
            db.execute("UPDATE source_intake SET retry_at=0")
            db.execute("UPDATE source_replies SET retry_at=0")

    def restart(self):
        self.voting = plugin.Voting(self.temp.name, "https://seharadar.com", self.request, Button, Markup)
        self.ready()

    async def tick(self, active=lambda: True):
        await self.voting.source_tick(self.bot, active)

    async def test_hashtag_boundaries_and_unmarked_messages(self):
        for prefix in ("#sources", "#source2", "#source_name", "x#source", "ع#source", "##source", "#Source"):
            self.message.text = prefix + " https://example.org/one"
            self.assertIsNone(plugin.source_urls(self.message))
            await self.voting.source(self.update, self.context)
        self.assertEqual(self.rows("source_messages"), [])
        self.bot.get_chat_member.assert_not_awaited()
        self.message.text = "https://example.org/#source"
        self.assertIsNone(plugin.source_urls(self.message))
        for prefix in ("#source", "😀 #source:", "(#source)", "نص #source\n"):
            self.message.text = prefix + " https://example.org/one"
            self.assertEqual(plugin.source_urls(self.message), ["https://example.org/one"])

    async def test_caption_hidden_and_visible_utf16_entities_deduplicate(self):
        text = "😀 #source شاهد https://EXAMPLE.org:443/one#part"
        visible = "https://EXAMPLE.org:443/one#part"
        hidden = NS(type="text_link", offset=len("😀 #source ".encode("utf-16-le")) // 2,
                    length=4, url="https://example.org/one")
        entity = NS(type="url", offset=len(text[:text.index("https")].encode("utf-16-le")) // 2,
                    length=len(visible))
        self.message.text, self.message.caption = None, text
        self.message.caption_entities = [hidden, entity]
        self.assertEqual(plugin.source_urls(self.message), ["https://example.org/one"])
        await self.voting.source(self.update, self.context)
        await self.tick()
        posts = [call for call in self.calls if call[0] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][2], {"bot_id": 987, "telegram_chat_id": plugin.CHAT_ID,
                         "telegram_user_id": 321, "message_id": 17, "url": "https://example.org/one"})

    async def test_unicode_url_entity_not_python_slice_and_invalid_entity_offsets(self):
        self.message.text = "😀 #source https://example.org/صحة"
        url = "https://example.org/صحة"
        self.message.entities = [NS(type="url", offset=11, length=len(url)),
                                 NS(type="url", offset=0, length=1),  # Half a surrogate pair.
                                 NS(type="url", offset=-1, length=4),
                                 NS(type="url", offset=9000, length=4)]
        self.assertEqual(plugin.source_urls(self.message), [url])
        self.message.entities = []
        self.message.text = "#source (https://example.org/a_(b))."
        self.assertEqual(plugin.source_urls(self.message), ["https://example.org/a_(b)"])

    async def test_edits_duplicates_replays_and_actor_reuse_do_not_add_urls(self):
        await self.voting.source(self.update, self.context)
        self.message.text += " https://example.org/edited"
        self.message.edit_date = object()
        await self.voting.source(self.update, self.context)
        self.message.edit_date = None
        self.actor.id = 999
        await self.voting.source(self.update, self.context)
        self.update.message = None  # Native edited_message update, effective_message still populated.
        await self.voting.source(self.update, self.context)
        self.assertEqual(len(self.rows("source_intake")), 2)
        self.assertEqual({row["actor"] for row in self.rows("source_intake")}, {321})
        await self.tick()
        await self.tick()
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 2)
        self.assertEqual(self.bot.send_message.await_count, 2)

    async def test_later_message_repeated_url_reuses_job_and_durable_result(self):
        self.message.text = "#source https://example.org/one https://EXAMPLE.org:443/one#fragment"
        await self.voting.source(self.update, self.context)
        await self.tick()
        self.assertEqual(len(self.items), 1)
        self.message.message_id = 18
        await self.voting.source(self.update, self.context)
        await self.tick()
        self.assertEqual(len(self.items), 2)
        self.assertEqual({item["job_id"] for item in self.items.values()}, {1})
        self.assertEqual({row["message"] for row in self.rows("source_intake")}, {17, 18})
        for item in self.items.values():
            item.update(status="published", story_id=1, publication_url="https://seharadar.com/one/")
        self.restart()
        self.calls.clear()
        await self.tick()
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))
        self.assertEqual(self.bot.send_message.await_count, 4)  # One acceptance/result per message.

    async def test_wrong_group_bots_anonymous_and_nonmembers(self):
        self.message.chat.id = -99
        await self.voting.source(self.update, self.context)
        self.bot.get_chat_member.assert_not_awaited()
        self.message.chat.id = plugin.CHAT_ID
        for actor in (None, NS(id=5, is_bot=True), NS(id=777000, is_bot=False), NS(id=0, is_bot=False)):
            self.update.effective_user = actor
            await self.voting.source(self.update, self.context)
        self.update.effective_user = self.actor
        self.message.sender_chat = NS(id=1)
        await self.voting.source(self.update, self.context)
        self.message.sender_chat = None
        for status in ("left", "kicked", "restricted"):
            self.bot.get_chat_member.return_value = NS(status=status, is_member=False)
            await self.voting.source(self.update, self.context)
        self.bot.get_chat_member.side_effect = TimeoutError("private")
        await self.voting.source(self.update, self.context)
        self.assertEqual(self.rows("source_messages"), [])
        self.request.assert_not_awaited()

    def test_source_normalization_and_rejected_url_forms(self):
        self.assertEqual(plugin.source_url("HTTPS://EXAMPLE.org:443/a?x=1#section"),
                         "https://example.org/a?x=1")
        self.assertEqual(plugin.source_url("http://[::1]:80/"), "http://[::1]/")
        for url in ("https://user:pass@example.org/", "https://example.org:0/", "https://[bad/",
                    "javascript:alert(1)", "ftp://example.org/", "https://example.org/a b",
                    "https://example.org/\x00", "https://example.org\\evil", "https://", "x" * 4097):
            with self.subTest(url=url), self.assertRaises(ValueError):
                plugin.source_url(url)

    async def test_bot_scoped_persistence_and_inactive_connection(self):
        await self.voting.source(self.update, self.context)
        await self.tick(lambda: False)
        self.request.assert_not_awaited()
        self.bot.id = 988
        await self.tick()
        self.request.assert_not_awaited()
        self.bot.send_message.assert_not_awaited()
        self.bot.id = 987
        await self.tick()
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 2)

    async def test_malformed_urls_and_no_urls_report_independently(self):
        self.message.text = "#source https://example.org:bad/ https://example.org/good"
        await self.voting.source(self.update, self.context)
        await self.tick()
        self.assertEqual([row["state"] for row in self.rows("source_intake")], ["rejected", "accepted"])
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)
        self.assertEqual(self.bot.send_message.await_count, 2)
        self.message.message_id = 18
        self.message.text = "#source بدون رابط"
        await self.voting.source(self.update, self.context)
        await self.tick()
        self.assertEqual(self.rows("source_intake")[-1]["state"], "rejected")

    async def test_backend_failure_one_url_does_not_block_another_and_recovers_restart(self):
        normal = self.request.side_effect

        async def flaky(method, path, payload=None):
            if method == "POST" and payload["url"].endswith("one"):
                # Backend committed before the response was lost.
                await normal(method, path, payload)
                raise ConnectionError("private token")
            return await normal(method, path, payload)

        self.request.side_effect = flaky
        await self.voting.source(self.update, self.context)
        await self.tick()
        self.assertEqual([row["state"] for row in self.rows("source_intake")], ["pending", "accepted"])
        self.assertNotIn("private", str(self.bot.send_message.call_args_list))
        self.request.side_effect = normal
        self.restart()
        await self.tick()
        self.assertEqual(len(self.items), 2)
        self.assertEqual([row["state"] for row in self.rows("source_intake")], ["accepted", "accepted"])
        replay = [payload for method, _, payload in self.calls if method == "POST" and payload["url"].endswith("one")]
        self.assertEqual(replay[0], replay[1])

    async def test_backend_rejection_is_per_url_and_not_retried(self):
        normal = self.request.side_effect

        async def rejected(method, path, payload=None):
            if method == "POST" and payload["url"].endswith("one"):
                raise plugin.BackendRejected(422)
            return await normal(method, path, payload)

        self.request.side_effect = rejected
        await self.voting.source(self.update, self.context)
        await self.tick()
        self.assertEqual([row["state"] for row in self.rows("source_intake")], ["rejected", "accepted"])
        self.restart()
        self.request.reset_mock()
        await self.tick()
        self.assertTrue(all(call.args[0] == "GET" for call in self.request.await_args_list))

    async def test_results_after_restart_are_get_only_and_failed_can_later_publish(self):
        await self.voting.source(self.update, self.context)
        await self.tick()
        first, second = self.items.values()
        first.update(status="failed", error="provider secret")
        second.update(status="published", story_id=2, publication_url="https://seharadar.com/two/")
        self.restart()
        self.calls.clear()
        await self.tick()
        self.assertEqual(len(self.calls), 1)  # Shared message status read, independent per-URL results.
        self.assertEqual(self.calls[0][0], "GET")
        self.assertIn("https://seharadar.com/two/", self.bot.send_message.call_args.kwargs["text"])
        self.assertNotIn("provider secret", str(self.bot.send_message.call_args_list))
        first.update(status="published", story_id=1, publication_url="https://seharadar.com/one/")
        self.restart()
        await self.tick()
        sends = self.bot.send_message.await_count
        self.restart()
        await self.tick()
        self.assertEqual(self.bot.send_message.await_count, sends)
        self.assertEqual({row["state"] for row in self.rows("source_intake")}, {"done"})
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))

    async def test_message_status_over_100_recovers_oldest_url_without_post_or_duplicate_reply(self):
        urls = [f"https://example.org/article-{index}" for index in range(101)]
        self.message.text = "#source " + " ".join(urls)
        await self.voting.source(self.update, self.context)
        await self.tick()
        self.assertEqual(len(self.items), 101)
        self.assertEqual({row["state"] for row in self.rows("source_intake")}, {"accepted"})
        normal = self.request.side_effect

        async def status_only(method, path, payload=None):
            self.assertEqual(method, "GET")
            result = await normal(method, path, payload)
            result["items"].sort(key=lambda item: item["id"], reverse=True)
            self.assertEqual(len(result["items"]), 101)
            self.assertEqual(result["items"][100]["url"], urls[0])
            return result

        self.request.side_effect = status_only
        self.request.reset_mock()
        self.calls.clear()
        self.bot.send_message.reset_mock()
        self.restart()
        await self.tick()  # The oldest URL is still pending after restart.
        self.assertEqual(self.rows("source_replies")[0]["phase"], "accepted")
        self.assertEqual(len(self.rows("source_replies")), 101)
        self.bot.send_message.assert_not_awaited()

        self.items[(17, urls[0])].update(status="published", story_id=1,
                                        publication_url="https://seharadar.com/oldest/")
        self.restart()
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        self.assertIn("https://seharadar.com/oldest/", self.bot.send_message.call_args.kwargs["text"])
        self.assertEqual(self.bot.send_message.call_args.kwargs["reply_to_message_id"], 17)
        rows = self.rows("source_intake")
        self.assertEqual(rows[0]["state"], "done")
        self.assertEqual(sum(row["state"] == "accepted" for row in rows), 100)
        self.restart()
        await self.tick()
        self.bot.send_message.assert_awaited_once()  # Persisted result barrier survives another restart.
        path = f"/api/telegram/fast-track?acquisition_version=1&bot_id=987&telegram_chat_id={plugin.CHAT_ID}&message_id=17"
        self.assertEqual(self.calls, [("GET", path, None)] * 3)  # One shared read per tick.
        self.assertTrue(all(call.args[0] == "GET" for call in self.request.await_args_list))

    async def test_ambiguous_send_and_interrupted_send_never_resend_or_resubmit(self):
        await self.voting.source(self.update, self.context)
        self.bot.send_message.side_effect = TimedOut("private")
        await self.tick()
        self.assertEqual({row["state"] for row in self.rows("source_replies")}, {"uncertain"})
        self.bot.send_message.reset_mock(side_effect=True)
        self.restart()
        self.calls.clear()
        await self.tick()
        self.bot.send_message.assert_not_awaited()
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))
        with sqlite3.connect(self.voting.database) as db:
            db.execute("UPDATE source_replies SET state='sending'")
        self.restart()
        await self.tick()
        self.assertEqual({row["state"] for row in self.rows("source_replies")}, {"uncertain"})
        self.bot.send_message.assert_not_awaited()

    async def test_definite_send_failure_retries_only_reply_after_backoff(self):
        await self.voting.source(self.update, self.context)
        self.bot.send_message.side_effect = RetryAfter(timedelta(seconds=60))
        await self.tick()
        self.assertEqual({row["state"] for row in self.rows("source_replies")}, {"pending"})
        self.assertTrue(all(row["retry_at"] > plugin.time.time() + 50 for row in self.rows("source_replies")))
        self.bot.send_message.reset_mock(side_effect=True)
        await self.tick()
        self.bot.send_message.assert_not_awaited()
        self.restart()
        self.calls.clear()
        await self.tick()
        self.assertEqual(self.bot.send_message.await_count, 2)
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))
        for call in self.bot.send_message.await_args_list:
            self.assertIsNone(call.kwargs["parse_mode"])
            self.assertEqual(call.kwargs["reply_to_message_id"], 17)

    async def test_cancellation_commits_send_barrier(self):
        await self.voting.source(self.update, self.context)
        self.bot.send_message.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.tick()
        self.assertEqual(self.rows("source_replies")[0]["state"], "sending")
        self.bot.send_message.reset_mock(side_effect=True)
        self.restart()
        await self.tick()
        self.assertEqual(self.rows("source_replies")[0]["state"], "uncertain")
        self.assertEqual(self.bot.send_message.await_count, 1)  # Only the other URL's acceptance.

    async def test_disconnect_after_backend_read_prevents_reply(self):
        active = True
        normal = self.request.side_effect

        async def disconnected(*args):
            nonlocal active
            result = await normal(*args)
            active = False
            return result

        await self.voting.source(self.update, self.context)
        self.request.side_effect = disconnected
        await self.tick(lambda: active)
        self.bot.send_message.assert_not_awaited()
        self.assertEqual(len(self.rows("source_replies")), 1)

    async def test_mismatched_response_cannot_report_success_and_other_urls_continue(self):
        normal = self.request.side_effect

        async def mismatched(method, path, payload=None):
            item = await normal(method, path, payload)
            if method == "POST" and payload["url"].endswith("one"):
                item["normalized_url"] = "https://evil.invalid/"
            return item

        self.request.side_effect = mismatched
        await self.voting.source(self.update, self.context)
        await self.tick()
        self.assertEqual([row["state"] for row in self.rows("source_intake")], ["pending", "accepted"])
        self.assertNotIn("evil.invalid", str(self.bot.send_message.call_args_list))


class AnnouncementLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_supervised_loop_initialization_reconnect_rewire_cancel_and_wrong_profile(self):
        with tempfile.TemporaryDirectory() as home:
            constants = ModuleType("hermes_constants")
            constants.get_hermes_home = lambda: Path(home)
            tasks = []

            def spawn(coro, **kwargs):
                task = asyncio.create_task(coro, name=kwargs["name"])
                tasks.append(task)
                return task

            ctx = NS(profile_name="seha-bot", register_platform_handler=unittest.mock.Mock(),
                     register_tool=unittest.mock.Mock(), spawn_task=unittest.mock.Mock(side_effect=spawn))
            entered, release = asyncio.Event(), asyncio.Event()
            seen = []

            async def tick(voting, bot, active):
                seen.append(bot)
                entered.set()
                await release.wait()
                # Simulate an awaited backend read returning after a factory replacement.
                if active():
                    await bot.send_message()

            real_sleep = asyncio.sleep

            async def sleep(seconds):
                self.assertEqual(seconds, 2)
                await real_sleep(0)

            with patch.dict(sys.modules, dict(telegram_modules(), hermes_constants=constants)), patch.dict(
                    os.environ, {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "synthetic"}, clear=True), patch.object(
                    plugin.Voting, "announcement_tick", tick), patch.object(
                    plugin.Voting, "source_tick", AsyncMock()), patch.object(plugin.asyncio, "sleep", sleep):
                plugin.register(ctx)
                factory = ctx.register_platform_handler.call_args.args[1]
                first = NS(running=False, bot=NS(send_message=AsyncMock()), add_handler=unittest.mock.Mock())
                adapter = NS(is_connected=False)
                factory(first, adapter)  # Native factory precedes initialize/connect.
                await real_sleep(0)
                self.assertEqual(seen, [])
                first.running = True
                await real_sleep(0)
                self.assertEqual(seen, [])
                adapter.is_connected = True
                await asyncio.wait_for(entered.wait(), 1)
                second = NS(running=True, bot=NS(send_message=AsyncMock()), add_handler=unittest.mock.Mock())
                factory(second, adapter)
                factory(second, adapter)  # Late handler rewiring still owns one loop.
                ctx.spawn_task.assert_called_once()
                release.set()
                for _ in range(5):
                    await real_sleep(0)
                first.bot.send_message.assert_not_awaited()
                self.assertIn(second.bot, seen)
                second.bot.send_message.assert_awaited()
                before = second.bot.send_message.await_count
                adapter.is_connected = False
                for _ in range(3):
                    await real_sleep(0)
                self.assertEqual(second.bot.send_message.await_count, before)
                adapter.is_connected = True
                ctx.profile_name = "other"
                for _ in range(3):
                    await real_sleep(0)
                self.assertEqual(second.bot.send_message.await_count, before)
                ctx.profile_name = "seha-bot"
                for _ in range(3):
                    await real_sleep(0)
                self.assertGreater(second.bot.send_message.await_count, before)
                tasks[0].cancel()  # Hermes unload/reload cancels supervised tasks.
                with self.assertRaises(asyncio.CancelledError):
                    await tasks[0]
                factory(second, adapter)
                self.assertEqual(len(tasks), 2)
                tasks[1].cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await tasks[1]
                ctx.profile_name = "other"
                plugin.register(ctx)
                ctx.register_platform_handler.call_args.args[1](second, adapter)
                self.assertEqual(len(tasks), 2)


class ToolContext:
    """Installed PluginContext's public registration signature, not an invented tool hook."""
    profile_name = "seha-bot"

    def __init__(self):
        self.tools = []
        self.platforms = []

    def register_tool(self, name: str, toolset: str, schema: dict, handler,
                      check_fn=None, requires_env=None, is_async: bool = False,
                      description: str = "", emoji: str = "", override: bool = False):
        self.tools.append(NS(name=name, toolset=toolset, schema=schema, handler=handler,
                             is_async=is_async, override=override))

    def register_platform_handler(self, platform, factory):
        self.platforms.append((platform, factory))


class CoverageToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "profiles" / "seha-bot"
        self.active_home = self.home
        self.metadata = {"HERMES_SESSION_PLATFORM": "telegram", "HERMES_SESSION_CHAT_ID": str(plugin.CHAT_ID),
                         "HERMES_SESSION_PROFILE": "seha-bot"}
        constants = ModuleType("hermes_constants")
        constants.get_hermes_home = lambda: self.active_home
        gateway = ModuleType("gateway")
        gateway.__path__ = []
        session = ModuleType("gateway.session_context")
        session.get_session_env = lambda name, default="": self.metadata.get(name, default)
        modules = patch.dict(sys.modules, {"hermes_constants": constants, "gateway": gateway,
                                          "gateway.session_context": session})
        modules.start()
        self.addCleanup(modules.stop)
        env = patch.dict(os.environ, {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "dedicated-test-token"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        requests = patch.object(plugin.API, "request", return_value={"drafts": [copy.deepcopy(ITEM)]})
        self.request = requests.start()
        self.addCleanup(requests.stop)
        self.ctx = ToolContext()
        plugin.register(self.ctx)
        self.tool = self.ctx.tools[0]

    def test_verified_registration_and_default_read_contract(self):
        self.assertEqual(len(self.ctx.tools), 1)
        self.assertEqual(self.tool.name, "seha_coverage_votes")
        self.assertEqual(self.tool.toolset, "seha_voting")
        self.assertFalse(self.tool.is_async)
        self.assertFalse(self.tool.override)
        self.assertEqual(self.tool.schema["parameters"], {
            "type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5}},
            "additionalProperties": False})
        result = json.loads(self.tool.handler({}, task_id="native-task", parent_agent=object()))
        self.request.assert_called_once_with("GET", "/api/telegram/drafts?limit=5", None)
        self.assertIn("not article quality", result["semantics"])
        self.assertIn("latest persisted vote wins", result["semantics"])
        item = result["drafts"][0]
        self.assertEqual(set(item), {"story_id", "ghost_post_id", "title", "body", "source_url", "feedback"})
        self.assertEqual(item["ghost_post_id"], POST)
        self.assertEqual(item["source_url"], ITEM["source_url"])
        self.assertEqual(item["feedback"], ITEM["feedback"])
        self.assertIn("نص & خبر", item["body"])
        for secret in ("script", "hidden", "javascript:", "<p>"):
            self.assertNotIn(secret, item["body"])

    def test_limits_and_no_actor_or_target_arguments(self):
        for limit in (1, 20):
            result = json.loads(self.tool.handler({"limit": limit}))
            self.assertIn("drafts", result)
            self.request.assert_called_with("GET", f"/api/telegram/drafts?limit={limit}", None)
        for args in ({"limit": True}, {"limit": 0}, {"limit": 21}, {"limit": "5"}, {"limit": None},
                     {"telegram_user_id": 321}, {"chat_id": plugin.CHAT_ID}, {"label": "like"},
                     {"ghost_post_id": POST}, [], None):
            with self.subTest(args=args):
                self.request.reset_mock()
                self.assertIn("error", json.loads(self.tool.handler(args)))
                self.request.assert_not_called()

    def test_current_shared_feedback_and_plaintext_bounds(self):
        for label, event_id in (("like", 9), ("ignore", 10), (None, 11)):
            item = dict(ITEM, title="ع" * 1000, html="<p>" + "ن" * 10000 + "</p>",
                        feedback={"label": label, "event_id": event_id})
            self.request.return_value = {"drafts": [item]}
            result = json.loads(self.tool.handler({}))["drafts"][0]
            self.assertEqual(result["feedback"], item["feedback"])
            self.assertEqual(len(result["title"]), 240)
            self.assertEqual(len(result["body"]), 1100)

    def test_group_platform_and_profile_context_cannot_be_guessed_from_kwargs(self):
        for key, value in (("HERMES_SESSION_CHAT_ID", "321"), ("HERMES_SESSION_CHAT_ID", ""),
                           ("HERMES_SESSION_PLATFORM", "discord"), ("HERMES_SESSION_PROFILE", "other")):
            original = self.metadata[key]
            self.metadata[key] = value
            result = json.loads(self.tool.handler({}, chat_id=plugin.CHAT_ID, profile="seha-bot"))
            self.assertIn("error", result)
            self.request.assert_not_called()
            self.metadata[key] = original
        self.active_home = self.home.parent / "another-profile"
        self.assertIn("error", json.loads(self.tool.handler({})))
        self.request.assert_not_called()

    def test_no_tool_registered_for_other_profiles(self):
        for name in ("default", "other", "custom"):
            ctx = ToolContext()
            ctx.profile_name = name
            plugin.register(ctx)
            self.assertEqual(ctx.tools, [])

    def test_failures_and_invalid_drafts_return_safe_json_without_retry(self):
        for response in ({"drafts": [dict(ITEM, source_url="javascript:evil")]},
                         {"drafts": [dict(ITEM, ghost_post_id="bad")]},
                         {"drafts": [dict(ITEM, feedback={"label": "quality", "event_id": 9})]},
                         {"drafts": [dict(ITEM, tags=["private"])]},
                         {"drafts": [ITEM, ITEM]}, {"drafts": "bad"}):
            self.request.reset_mock()
            self.request.return_value = response
            self.assertEqual(json.loads(self.tool.handler({})),
                             {"error": "Coverage votes unavailable; no changes were made."})
            self.request.assert_called_once()
        self.request.reset_mock()
        self.request.side_effect = TimeoutError("Bearer dedicated-test-token https://private.invalid")
        raw = self.tool.handler({})
        self.assertIn("error", json.loads(raw))
        self.assertNotIn("dedicated-test-token", raw)
        self.assertNotIn("private.invalid", raw)
        self.request.assert_called_once_with("GET", "/api/telegram/drafts?limit=5", None)


if __name__ == "__main__":
    unittest.main()
