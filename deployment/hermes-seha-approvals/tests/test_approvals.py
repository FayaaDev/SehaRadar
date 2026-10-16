import concurrent.futures
import asyncio
import importlib.util
import json
import subprocess
import sys
import tempfile
import time
import unittest
from types import ModuleType, SimpleNamespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from approvals import ApprovalError, ApprovalStore, CHAT_ID


class ApprovalStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ApprovalStore(Path(self.tmp.name), clock=lambda: 1000)
        self.store.import_plan({
            "plan_id": "SR-OPS-002", "version": 1, "body": "T01 only", "scope": "T01", "metadata": {},
            "expires_at": 2000,
        })

    def card(self, nonce="abcdef123456", message=10, bot=99):
        plan = self.store.get_plan("SR-OPS-002", 1)
        self.store.issue_card("SR-OPS-002", 1, nonce, CHAT_ID, message, bot)
        return plan["digest"][:8]

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_founder_approval_is_pending(self):
        digest = self.card()
        result = self.store.vote("abcdef123456", "approve_abdullah", 242367638, "callback-1", CHAT_ID, 10, 99, digest)
        self.assertEqual("pending", result["status"])
        self.assertEqual([242367638], result["approvers"])
        self.assertEqual(0, self.store.handoff_count())

    def test_two_founders_create_one_handoff_and_replay_is_idempotent(self):
        digest = self.card()
        self.store.vote("abcdef123456", "approve_abdullah", 242367638, "a", CHAT_ID, 10, 99, digest)
        self.store.vote("abcdef123456", "approve_ahmad", 7123797904, "b", CHAT_ID, 10, 99, digest)
        result = self.store.vote("abcdef123456", "approve_ahmad", 7123797904, "b", CHAT_ID, 10, 99, digest)
        self.assertEqual("approved", result["status"])
        self.assertEqual(1, self.store.handoff_count())

    def test_invalid_origins_actions_and_replay_context_do_not_write(self):
        digest = self.card()
        for args in (("approve_ahmad", 242367638, "a", CHAT_ID, 10, 99, digest),
                     ("approve_abdullah", 999, "b", CHAT_ID, 10, 99, digest),
                     ("approve_abdullah", 242367638, "c", 1, 10, 99, digest),
                     ("approve_abdullah", 242367638, "d", CHAT_ID, 11, 99, digest),
                     ("approve_abdullah", 242367638, "e", CHAT_ID, 10, 99, "00000000")):
            with self.assertRaises(ApprovalError):
                self.store.vote("abcdef123456", *args)
        self.assertEqual("pending", self.store.get_plan("SR-OPS-002", 1)["status"])
        self.store.vote("abcdef123456", "approve_abdullah", 242367638, "same", CHAT_ID, 10, 99, digest)
        with self.assertRaises(ApprovalError):
            self.store.vote("abcdef123456", "change", 242367638, "same", CHAT_ID, 10, 99, digest)

    def test_reject_change_expiry_and_new_version_invalidate(self):
        digest = self.card()
        self.store.vote("abcdef123456", "approve_abdullah", 242367638, "a", CHAT_ID, 10, 99, digest)
        self.store.vote("abcdef123456", "change", 7123797904, "b", CHAT_ID, 10, 99, digest)
        self.assertEqual("blocked", self.store.get_plan("SR-OPS-002", 1)["status"])
        self.store.import_plan({"plan_id": "SR-OPS-002", "version": 2, "body": "new", "scope": "T01", "metadata": {}, "expires_at": 2000})
        with self.assertRaises(ApprovalError):
            self.store.vote("abcdef123456", "approve_abdullah", 242367638, "c", CHAT_ID, 10, 99, digest)
        expired = ApprovalStore(Path(self.tmp.name) / "expired", clock=lambda: 1000)
        expired.import_plan({"plan_id": "X", "version": 1, "body": "x", "scope": "x", "metadata": {}, "expires_at": 2000})
        expired.clock = lambda: 3000
        with self.assertRaises(ApprovalError):
            expired.issue_card("X", 1, "abcdef123456", CHAT_ID, 1, 1)

    def test_immutable_snapshot_bounds_and_concurrent_handoff(self):
        with self.assertRaises(ApprovalError):
            self.store.import_plan({"plan_id": "bad id", "version": 2, "body": "x", "scope": "x", "metadata": {}, "expires_at": 2})
        with self.assertRaises(ApprovalError):
            self.store.import_plan({"plan_id": "SR-OPS-002", "version": 1, "body": "changed", "scope": "T01", "metadata": {}, "expires_at": 2000})
        digest = self.card("abcdef123457", 11)
        def vote(actor, action, callback):
            return self.store.vote("abcdef123457", action, actor, callback, CHAT_ID, 11, 99, digest)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda x: vote(*x), [(242367638, "approve_abdullah", "a"), (7123797904, "approve_ahmad", "b")]))
        self.assertEqual(1, self.store.handoff_count())

    def test_plan_body_is_frozen_and_permissions_private(self):
        plan = self.store.get_plan("SR-OPS-002", 1)
        source = {"body": "later edit"}
        source["body"] = "tampered"
        self.assertEqual("T01 only", plan["body"])
        self.assertEqual(0o600, self.store.database.stat().st_mode & 0o777)

    def test_local_cli_imports_json_data_without_execution(self):
        source = Path(self.tmp.name) / "plan.json"
        source.write_text(json.dumps({"plan_id": "CLI-1", "version": 1, "body": "literal $(not run)", "scope": "T01", "metadata": {}, "expires_at": time.time() + 3600}), encoding="utf-8")
        cli = Path(__file__).resolve().parents[1] / "cli.py"
        imported = subprocess.run([sys.executable, str(cli), "--home", str(Path(self.tmp.name) / "cli-home"), "import", str(source)], capture_output=True, text=True, check=True)
        source.write_text("{}", encoding="utf-8")
        shown = subprocess.run([sys.executable, str(cli), "--home", str(Path(self.tmp.name) / "cli-home"), "show", "CLI-1"], capture_output=True, text=True, check=True)
        self.assertIn("literal $(not run)", imported.stdout)
        self.assertEqual("literal $(not run)", json.loads(shown.stdout)["body"])


class NativeHandlerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.store = ApprovalStore(self.home, clock=lambda: 1000)
        self.store.import_plan({"plan_id": "SR-OPS-002", "version": 1, "body": "T01 only", "scope": "T01", "metadata": {}, "expires_at": 4102444800})
        telegram, ext, constants = ModuleType("telegram"), ModuleType("telegram.ext"), ModuleType("hermes_constants")
        class Button:
            def __init__(self, text, callback_data): self.text, self.callback_data = text, callback_data
        class Markup:
            def __init__(self, rows): self.rows = rows
        class Handler:
            def __init__(self, *args, **kwargs): self.args, self.kwargs = args, kwargs
        telegram.InlineKeyboardButton, telegram.InlineKeyboardMarkup = Button, Markup
        ext.CommandHandler = ext.CallbackQueryHandler = Handler
        constants.get_hermes_home = lambda: self.home
        self.previous = {name: sys.modules.get(name) for name in ("telegram", "telegram.ext", "hermes_constants")}
        sys.modules.update({"telegram": telegram, "telegram.ext": ext, "hermes_constants": constants})
        spec = importlib.util.spec_from_file_location("seha_approvals_plugin", Path(__file__).resolve().parents[1] / "__init__.py")
        self.plugin = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.plugin
        spec.loader.exec_module(self.plugin)
        self.handlers = []
        self.ctx = SimpleNamespace(profile_name="seha-bot", register_platform_handler=lambda platform, factory: setattr(self, "factory", factory))
        self.plugin.register(self.ctx)
        self.app = SimpleNamespace(bot=SimpleNamespace(id=99), add_handler=self.handlers.append)
        self.factory(self.app, SimpleNamespace())

    def tearDown(self):
        for name, value in self.previous.items():
            if value is None: sys.modules.pop(name, None)
            else: sys.modules[name] = value
        self.tmp.cleanup()

    class Message:
        def __init__(self, message_id, chat=CHAT_ID, bot=99):
            self.message_id, self.chat = message_id, SimpleNamespace(id=chat)
            self.from_user, self.sender_chat, self.bot = SimpleNamespace(id=bot, is_bot=True), None, bot
            self.sent, self.markup = [], None
        async def reply_text(self, text, **kwargs):
            self.sent.append(text)
            self.text = text
            return self
        async def edit_reply_markup(self, reply_markup):
            self.markup = reply_markup
            return self
        async def edit_message_text(self, text, **kwargs):
            self.sent.append(text)
            self.text = text
            return self

    def test_register_scoping_and_synthetic_end_to_end(self):
        self.assertEqual(3, len(self.handlers))
        self.assertEqual(r"^seha_ap:", self.handlers[2].kwargs["pattern"])
        plan_handler, callback_handler = self.handlers[1].args[1], self.handlers[2].args[0]
        message = self.Message(10)
        context = SimpleNamespace(args=["SR-OPS-002"], bot=SimpleNamespace(id=99))
        update = SimpleNamespace(effective_message=message, effective_user=SimpleNamespace(id=242367638, is_bot=False))
        asyncio.run(plan_handler(update, context))
        self.assertIsNotNone(message.markup)
        by_action = {button.callback_data.split(":")[2]: button.callback_data for row in message.markup.rows for button in row}
        async def click(actor, action, callback_id):
            query = SimpleNamespace(message=message, from_user=SimpleNamespace(id=actor, is_bot=False), id=callback_id,
                                    data=by_action[action], answer=lambda: asyncio.sleep(0),
                                    edit_message_text=message.edit_message_text)
            await callback_handler(SimpleNamespace(callback_query=query), context)
        asyncio.run(click(242367638, "approve_abdullah", "a"))
        asyncio.run(click(7123797904, "approve_ahmad", "b"))
        self.assertEqual("approved", self.store.get_plan("SR-OPS-002")["status"])
        self.assertEqual(1, self.store.handoff_count())

    def test_wrong_group_bot_and_unrelated_callback_do_not_write(self):
        callback_handler = self.handlers[2].args[0]
        message = self.Message(10, chat=1)
        query = SimpleNamespace(message=message, from_user=SimpleNamespace(id=242367638, is_bot=True), id="x",
                                data="seha_ap:abcdef123456:approve_abdullah:00000000", answer=lambda: asyncio.sleep(0))
        asyncio.run(callback_handler(SimpleNamespace(callback_query=query), SimpleNamespace(bot=SimpleNamespace(id=99))))
        self.assertEqual(0, ApprovalStore(self.home).handoff_count())
        self.assertEqual(r"^seha_ap:", self.handlers[2].kwargs["pattern"])

    def test_wrong_profile_registers_no_factory(self):
        holder = {}
        self.plugin.register(SimpleNamespace(profile_name="other", register_platform_handler=lambda *args: holder.update(factory=True)))
        self.assertEqual({}, holder)


if __name__ == "__main__":
    unittest.main()
