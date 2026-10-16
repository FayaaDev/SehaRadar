"""Staged approval UI tests using the real, unchanged ApprovalStore."""
import asyncio
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import patch

from test_telegram_ops import Message


class ApprovalUXTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        source = Path(__file__).resolve().parents[3] / 'deployment/hermes-seha-approvals/__init__.py'
        spec = importlib.util.spec_from_file_location('staged_approval_ux', source)
        self.plugin = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.plugin
        self.addCleanup(lambda: sys.modules.pop(spec.name, None))
        spec.loader.exec_module(self.plugin)
        self.store = self.plugin.ApprovalStore(self.home)
        self.plan = self.store.import_plan(dict(plan_id='TEST', version=1, body='<b>frozen</b>', scope='test only', metadata={}, expires_at=4102444800))
        telegram, ext, constants = ModuleType('telegram'), ModuleType('telegram.ext'), ModuleType('hermes_constants')
        telegram.InlineKeyboardButton = lambda text, **kw: NS(text=text, **kw)
        telegram.InlineKeyboardMarkup = lambda rows: rows
        ext.CommandHandler = ext.CallbackQueryHandler = lambda *args, **kw: NS(args=args, kwargs=kw)
        constants.get_hermes_home = lambda: self.home
        self.patcher = patch.dict(sys.modules, {'telegram':telegram,'telegram.ext':ext,'hermes_constants':constants})
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.handlers = []
        ctx = NS(profile_name='seha-bot', register_platform_handler=lambda platform, factory: factory(NS(add_handler=self.handlers.append), NS()))
        self.plugin.register(ctx)
        self.context = NS(args=['TEST'], bot=NS(id=99))
        self.message = Message()
        self.update = NS(effective_message=self.message, effective_user=NS(id=7123797904, is_bot=False))
        asyncio.run(self.handlers[1].args[1](self.update, self.context))
        self.card = self.message.sent[-1][2]
        self.actions = {button.callback_data.split(':')[2]:button for row in self.card.markup for button in row}
    def click(self, action, actor=7123797904):
        self.alerts = []
        async def answer(**kwargs):
            self.alerts.append(kwargs)
        async def edit(text, **kwargs):
            self.card.text = text
            return self.card
        query = NS(message=self.card, from_user=NS(id=actor, is_bot=False), id='offline-query',
                   data=self.actions[action].callback_data, answer=answer, edit_message_text=edit)
        asyncio.run(self.handlers[2].args[0](NS(callback_query=query), self.context))
    def test_founder_labels_change_without_changing_immutable_protocol(self):
        self.assertEqual('موافقة Fayaa', self.actions['approve_ahmad'].text)
        self.assertEqual('موافقة Dab', self.actions['approve_abdullah'].text)
        self.assertIn('Fayaa: pending', self.card.text)
        self.assertIn('Dab: pending', self.card.text)
        self.assertTrue(self.card.text.startswith(self.plugin.consent_text(self.plan)))
        self.assertEqual(self.plan['digest'], self.store.get_plan('TEST')['digest'])
    def test_wrong_founder_click_warns_explicitly_without_recording_vote(self):
        self.click('approve_abdullah', actor=7123797904)
        self.assertTrue(any(a.get('show_alert') is True and 'Dab' in a.get('text','') for a in self.alerts))
        self.assertEqual({'abdullah':'pending','ahmad':'pending'}, self.store.get_plan('TEST')['decisions'])
        self.click('approve_ahmad', actor=7123797904)
        self.assertEqual('approved', self.store.get_plan('TEST')['decisions']['ahmad'])
        self.assertIn('Fayaa: approved', self.card.text)
    def test_plain_mode_is_non_null_and_long_plan_lists_are_chunked(self):
        self.assertEqual('', self.message.sent[0][1]['parse_mode'])
        # List display may split, but frozen consent cards must remain whole.
        for i in range(70):
            self.store.import_plan(dict(plan_id='PLAN-' + str(i) + '-' + 'x'*60, version=1,
                                        body='literal', scope='', metadata={}, expires_at=4102444800))
        start = len(self.message.sent)
        asyncio.run(self.handlers[0].args[1](self.update, self.context))
        replies = self.message.sent[start:]
        self.assertGreater(len(replies), 1)
        for text, kw, _ in replies:
            self.assertLessEqual(len(text.encode('utf-16-le')) // 2, 4000)
            self.assertEqual('', kw['parse_mode'])
        self.assertIn('PLAN-69-', ''.join(r[0] for r in replies))


if __name__ == '__main__':
    unittest.main()
