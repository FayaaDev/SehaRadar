"""Synthetic native-Hermes/PTB adapter checks; no SDK, network, or live writes."""
import copy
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
ITEM = {"story_id": 7, "ghost_post_id": POST, "title": "عنوان <b>حالي</b>",
        "html": '<p>نص &amp; خبر</p><script>secret script</script><style>hidden</style>'
                '<p><a href="javascript:evil()">رابط</a></p>',
        "source_url": "https://example.org/source", "feedback": {"label": None, "event_id": None}}


class Button:
    def __init__(self, text, callback_data):
        self.text, self.callback_data = text, callback_data


class Markup:
    def __init__(self, rows):
        self.inline_keyboard = rows


class Handler:
    def __init__(self, *args, **kwargs):
        self.args, self.kwargs = args, kwargs


class VotingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.calls = []
        self.item = copy.deepcopy(ITEM)

        async def request(method, path, payload=None):
            self.calls.append((method, path, copy.deepcopy(payload)))
            if method == "POST":
                self.item["feedback"] = {"label": None if payload["label"] == "clear" else payload["label"], "event_id": 9}
                return {"feedback": self.item["feedback"].copy(), "event_id": 9, "replayed": False}
            if path.startswith("/api/telegram/drafts?"):
                return {"drafts": [copy.deepcopy(self.item)]}
            return copy.deepcopy(self.item)

        self.request = AsyncMock(side_effect=request)
        self.voting = plugin.Voting(self.temp.name, "https://seharadar.com", self.request, Button, Markup)
        self.actor = NS(id=321, is_bot=False)
        self.bot = NS(id=987, get_chat_member=AsyncMock(return_value=NS(status="member")))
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
                         ["👍 يستحق التغطية", "👎 لا يستحق", "↩ مسح التصويت", "تحديث"])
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
                     original.rsplit(":", 1)[0] + ":publish"):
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
        self.assertIn("تم تأكيد", self.message.reply_text.call_args.args[0])

    async def test_duplicate_callback_passes_same_id_and_displays_latest_state(self):
        await self.issue()
        saved_request = self.request.side_effect

        async def replay(method, path, payload=None):
            if method == "POST":
                self.calls.append((method, path, copy.deepcopy(payload)))
                return {"feedback": {"label": "ignore", "event_id": 12}, "event_id": 9, "replayed": True}
            result = await saved_request(method, path, payload)
            result["feedback"] = {"label": "ignore", "event_id": 12}
            return result

        self.request.side_effect = replay
        for _ in range(2):
            await self.voting.callback(self.update, self.context)
        posts = [payload for method, _, payload in self.calls if method == "POST"]
        self.assertEqual(posts[0], posts[1])
        self.assertIn("👎 لا يستحق", self.query.edit_message_text.call_args.args[0])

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

    async def test_malformed_save_response_is_not_acknowledged_or_retried(self):
        await self.issue()
        self.request.side_effect = None
        for response in ({"feedback": {"label": "like", "event_id": 1}, "event_id": True, "replayed": False},
                         {"feedback": {"label": None, "event_id": None}, "event_id": 1, "replayed": True},
                         {"feedback": {"label": "clear", "event_id": 1}, "event_id": 1, "replayed": False}):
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
        self.assertEqual([method for method, _, _ in self.calls], ["POST", "GET"])
        self.assertIn("حُفظ التصويت", self.message.reply_text.call_args.args[0])
        self.assertNotIn("expired", self.message.reply_text.call_args.args[0])

    async def test_read_failure_after_save_does_not_repeat_write(self):
        await self.issue()
        saved_request = self.request.side_effect

        async def unreadable(method, path, payload=None):
            if method == "GET":
                raise TimeoutError()
            return await saved_request(method, path, payload)

        self.request.side_effect = unreadable
        await self.voting.callback(self.update, self.context)
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)
        self.assertIn("حُفظ التصويت", self.message.reply_text.call_args.args[0])

    async def test_clear_refresh_and_restart_mapping(self):
        markup = await self.issue()
        self.voting = plugin.Voting(self.temp.name, "https://seharadar.com", self.request, Button, Markup)
        self.query.data = markup.inline_keyboard[1][0].callback_data
        await self.voting.callback(self.update, self.context)
        self.assertEqual(self.calls[0][2]["label"], "clear")
        self.assertIn("لم يُسجّل تصويت", self.query.edit_message_text.call_args.args[0])
        self.calls.clear()
        self.query.data = markup.inline_keyboard[1][1].callback_data
        await self.voting.callback(self.update, self.context)
        self.assertEqual([method for method, _, _ in self.calls], ["GET"])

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
    def test_native_factory_scoped_sdk_lazy_and_other_platforms_preserved(self):
        with tempfile.TemporaryDirectory() as home:
            constants = ModuleType("hermes_constants")
            constants.get_hermes_home = lambda: Path(home)
            ctx = NS(profile_name="seha-bot", register_platform_handler=unittest.mock.Mock(),
                     register_tool=unittest.mock.Mock())
            env = {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "dedicated-test-token"}
            with patch.dict(sys.modules, {"hermes_constants": constants, "telegram": None, "telegram.ext": None}), patch.dict(os.environ, env, clear=True):
                plugin.register(ctx)
            ctx.register_platform_handler.assert_called_once()
            platform, factory = ctx.register_platform_handler.call_args.args
            self.assertEqual(platform, "telegram")
            telegram = ModuleType("telegram")
            telegram.InlineKeyboardButton, telegram.InlineKeyboardMarkup = Button, Markup
            ext = ModuleType("telegram.ext")
            ext.CommandHandler = ext.CallbackQueryHandler = Handler
            app = NS(add_handler=unittest.mock.Mock())
            with patch.dict(sys.modules, {"telegram": telegram, "telegram.ext": ext}):
                factory(app, object())
            handlers = [call.args[0] for call in app.add_handler.call_args_list]
            self.assertEqual(handlers[0].args[0], "votes")
            self.assertEqual(handlers[1].kwargs, {"pattern": r"^seha_vote:"})
            self.assertEqual(app.add_handler.call_count, 2)
            ctx.register_tool.assert_called_once()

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
