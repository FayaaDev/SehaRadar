"""Offline native handler tests; no Telegram transport or synthetic production Updates."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from seha_ops.telegram import Operations, CHAT_ID, FOUNDERS


class Message:
    def __init__(self, number=10, chat=CHAT_ID, bot=99):
        self.chat = NS(id=chat)
        self.message_id = number
        self.from_user = NS(id=bot, is_bot=True)
        self.sender_chat = None
        self.sent = []
        self.markup = None
        self.text = ''
    async def reply_text(self, text, **kwargs):
        child = Message(self.message_id + len(self.sent) + 1)
        child.text = text
        self.sent.append((text, kwargs, child))
        return child
    async def edit_reply_markup(self, **kwargs):
        self.markup = kwargs.get('reply_markup')
        return self


class StoreDouble:
    """Contract double until the canonical core is integrated."""
    def __init__(self, database):
        self.database = database
        self.tasks = []
        self.expenses = []
        self.reimbursements = []
    def create_task(self, actor_id, title, **fields):
        row = dict(id='task-1', title=title, status='todo', revision=1, **fields)
        self.tasks.append(row)
        return row
    def list_tasks(self, waiting_on=None):
        return [x for x in self.tasks if waiting_on is None or x.get('waiting_on') == waiting_on]
    def get_task(self, task_id):
        return next((x for x in self.tasks if x['id'] == task_id), None)
    def add_expense(self, actor_id, **fields):
        row = dict(id='expense-' + str(len(self.expenses)+1), **fields)
        self.expenses.append(row)
        return row
    def list_expenses(self):
        return self.expenses
    def list_reimbursements(self):
        return self.reimbursements
    def confirm_expense(self, actor_id, expense_id, **fields):
        row = next(x for x in self.expenses if x['id'] == expense_id)
        row.update(fields, payment_confirmed=True)
        return row
    def add_reimbursement(self, actor_id, **fields):
        row = dict(id='reimbursement-1', **fields)
        self.reimbursements.append(row)
        return row
    def expense_summary(self):
        return {'currencies':{}, 'coverage':'recorded-only'}
    def update_task(self, actor_id, task_id, changes, expected_revision):
        row = self.get_task(task_id)
        if row['revision'] != expected_revision:
            raise ValueError('revision conflict')
        row.update(changes)
        row['revision'] += 1
        return row


class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = StoreDouble(Path(self.tmp.name) / 'ops.sqlite3')
        self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
        self.message = Message()
        self.update = NS(effective_message=self.message, effective_user=NS(id=7123797904, is_bot=False), callback_query=None)
        self.context = NS(args=[], bot=NS(id=99))
    def command(self, name, payload=None):
        self.context.args = [] if payload is None else [json.dumps(payload, ensure_ascii=False)]
        asyncio.run(self.ops.command(name, self.update, self.context))
    def text(self):
        return '\n'.join(row[0] for row in self.message.sent)
    def test_create_list_waiting_update_share_the_same_store(self):
        self.command('addtask', {'title':'<b>تجربة</b>', 'waiting_on':'Fayaa'})
        self.assertEqual('<b>تجربة</b>', self.store.tasks[0]['title'])
        self.command('tasks')
        self.command('waiting')
        self.assertIn('task-1', self.text())
        self.command('taskupdate', {'id':'task-1','revision':1,'changes':{'status':'blocked','blocker':'مراجعة'}})
        self.assertEqual('blocked', self.store.tasks[0]['status'])
        self.assertEqual(2, self.store.tasks[0]['revision'])
        self.assertTrue(all(kw.get('parse_mode') == '' for _, kw, _ in self.message.sent))

    def test_menu_buttons_route_read_actions_and_deny_nonfounder_admin(self):
        self.command('ops')
        buttons = [b for row in self.message.sent[-1][1]['reply_markup'] for b in row]
        self.assertEqual({'tasks','waiting','addtask','plans','votes','expenses','report'},
                         {b.callback_data.split(':')[1] for b in buttons})
        self.update.effective_user.id = 555
        self.command('addtask', {'title':'forbidden'})
        self.assertEqual([], self.store.tasks)
        query = NS(message=self.message, from_user=self.update.effective_user,
                   data='seha_ops:votes', answer=lambda **kw: asyncio.sleep(0))
        self.update.callback_query = query
        asyncio.run(self.ops.callback(self.update, self.context))
        self.assertIn('/votes', self.text())
        query.data = 'seha_ops:tasks'
        before = len(self.message.sent)
        asyncio.run(self.ops.callback(self.update, self.context))
        self.assertEqual(before, len(self.message.sent))
        self.update.effective_user.id = 7123797904
        query.data = 'seha_ops:addtask'
        asyncio.run(self.ops.callback(self.update, self.context))
        self.assertIn('/addtask', self.text())
    def click_proposal(self, actor=7123797904, action='confirm', card=None, data=None):
        card = card or self.message.sent[-1][2]
        data = data or card.markup[0][0].callback_data
        if action != 'confirm':
            data = data.rsplit(':', 1)[0] + ':' + action
        query = NS(message=card, from_user=NS(id=actor, is_bot=False), data=data,
                   id='callback-' + str(getattr(self, 'click_count', 0)), answer=lambda **kw: asyncio.sleep(0))
        self.click_count = getattr(self, 'click_count', 0) + 1
        update = NS(callback_query=query, effective_message=card, effective_user=query.from_user)
        asyncio.run(self.ops.callback(update, self.context))
        return card, data

    def test_invoice_unconfirmed_then_durable_founder_confirmation_and_replay(self):
        self.command('expense', {'vendor':'host','invoice_id':'i1','amount':'11.01','currency':'SAR'})
        self.assertEqual(1, len(self.store.expenses))
        self.assertFalse(self.store.expenses[0]['payment_confirmed'])
        payload = {'expense_id':'expense-1','payer':'Fayaa','paid_on':'2026-10-16','evidence':'receipt'}
        self.command('confirmexpense', payload)
        self.assertFalse(self.store.expenses[0]['payment_confirmed'])
        card = self.message.sent[-1][2]
        data = card.markup[0][0].callback_data
        self.assertEqual(2, len(card.markup[0]))
        # New native controller reopens the same SQLite binding after restart.
        self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
        self.click_proposal(actor=242367638, card=card, data=data)
        self.assertFalse(self.store.expenses[0]['payment_confirmed'])
        self.click_proposal(card=card, data=data)
        self.assertTrue(self.store.expenses[0]['payment_confirmed'])
        self.store.expenses[0]['evidence'] = 'later-record'
        self.click_proposal(card=card, data=data)
        self.assertEqual('later-record', self.store.expenses[0]['evidence'])
    def test_reimbursement_is_proposed_and_cancel_or_confirm_is_durable(self):
        payload = {'from_founder':'Dab','to_founder':'Fayaa','amount':'5.505','currency':'SAR',
                   'paid_on':'2026-10-16','evidence':'bank receipt','reference':'r1'}
        self.command('reimburse', payload)
        self.assertEqual([], self.store.reimbursements)
        card, data = self.click_proposal(action='cancel')
        self.click_proposal(card=card, data=data)
        self.assertEqual([], self.store.reimbursements)
        payload['reference'] = 'r2'
        self.command('reimburse', payload)
        card, data = self.click_proposal()
        self.click_proposal(card=card, data=data)
        self.assertEqual(1, len(self.store.reimbursements))
        self.assertEqual('5.505', self.store.reimbursements[0]['amount'])
        self.command('expenses')
        self.assertIn('r2', self.text())
        self.assertIn('السجلات', self.text())
    def test_report_and_long_untrusted_text_are_plain_utf16_chunks(self):
        report = '<b>unsafe</b> & ' + '😀' * 4500
        self.ops.report_renderer = lambda store: report
        self.command('report')
        chunks = [text for text, _, _ in self.message.sent]
        self.assertEqual(report, ''.join(chunks))
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(x.encode('utf-16-le')) // 2 <= 4000 for x in chunks))
        self.assertTrue(all(kw['parse_mode'] == '' for _, kw, _ in self.message.sent))
        self.store.list_tasks = lambda **kw: (_ for _ in ()).throw(RuntimeError('SECRET path password'))
        self.command('tasks')
        self.assertNotIn('SECRET', self.text())
        self.assertIn('تعذّر', self.message.sent[-1][0])

    def test_money_rejects_wrong_bound_identity_expiry_stale_and_uncertainty(self):
        self.command('expense', {'vendor':'host','invoice_id':'i1','amount':'11.01','currency':'SAR'})
        self.command('confirmexpense', {'expense_id':'expense-1','payer':'Fayaa','paid_on':'2026-10-16','evidence':'receipt'})
        card = self.message.sent[-1][2]
        data = card.markup[0][0].callback_data
        for target, field, bad in ((card.chat, 'id', 1), (card, 'message_id', 400),
                                   (card.from_user, 'id', 100), (card.from_user,'is_bot',False),
                                   (card, 'sender_chat', NS(id=1))):
            good = getattr(target, field)
            setattr(target, field, bad)
            self.click_proposal(card=card, data=data)
            self.assertFalse(self.store.expenses[0]['payment_confirmed'])
            setattr(target, field, good)
        old_clock = self.ops.clock
        self.ops.clock = lambda: old_clock() + 601
        self.click_proposal(card=card, data=data)
        self.assertFalse(self.store.expenses[0]['payment_confirmed'])
        self.ops.clock = old_clock
        self.store.expenses[0]['evidence'] = 'changed'
        self.click_proposal(card=card, data=data)
        self.assertFalse(self.store.expenses[0]['payment_confirmed'])
        self.store.expenses[0].pop('evidence')
        calls = []
        def uncertain(*args, **kwargs):
            calls.append(1)
            raise RuntimeError('secret')
        self.store.confirm_expense = uncertain
        self.click_proposal(card=card, data=data)
        self.click_proposal(card=card, data=data)
        self.assertEqual([1], calls)
        with self.ops.db() as db:
            self.assertEqual('uncertain', db.execute('SELECT state FROM ops_telegram_proposals').fetchone()[0])
    def test_native_plugin_registers_commands_scoped_to_profile_home(self):
        import importlib.util
        import sys
        from types import ModuleType
        from unittest.mock import patch
        root = Path(__file__).resolve().parents[3]
        source = root / 'deployment/hermes-seha-operations/__init__.py'
        self.assertTrue(source.is_file(), 'native registration artifact is required')
        module_spec = importlib.util.spec_from_file_location('staged_operations', source)
        plugin = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(plugin)
        telegram, ext, constants = ModuleType('telegram'), ModuleType('telegram.ext'), ModuleType('hermes_constants')
        telegram.InlineKeyboardButton = lambda text, **kw: NS(text=text, **kw)
        telegram.InlineKeyboardMarkup = lambda rows: rows
        ext.CommandHandler = ext.CallbackQueryHandler = lambda *a, **kw: NS(args=a, kwargs=kw)
        home = Path(self.tmp.name)
        current_home = [home]
        constants.get_hermes_home = lambda: current_home[0]
        factories, handlers = [], []
        ctx = NS(profile_name='seha-bot', register_platform_handler=lambda platform, factory: factories.append((platform,factory)))
        with patch.dict(sys.modules, {'telegram':telegram,'telegram.ext':ext,'hermes_constants':constants}):
            plugin.register(ctx)
            self.assertEqual('telegram', factories[0][0])
            factories[0][1](NS(add_handler=handlers.append), NS())
            commands = {h.args[0] for h in handlers if isinstance(h.args[0], str)}
            self.assertEqual({'ops','tasks','waiting','addtask','taskupdate','expenses','expense','confirmexpense','reimburse','report'}, commands)
            self.assertEqual({'^seha_ops:', '^seha_money:'}, {h.kwargs['pattern'] for h in handlers if 'pattern' in h.kwargs})
            callback = next(h.args[1] for h in handlers if h.args[0] == 'addtask')
            self.context.args = ['{"title":"native"}']
            asyncio.run(callback(self.update, self.context))
            from seha_ops.store import Store
            canonical = Store(home / 'state/seha-operations/operations.sqlite3')
            self.assertEqual('native', canonical.list_tasks()[0]['title'])
            approval_spec = importlib.util.spec_from_file_location('native_report_approval_store', root / 'deployment/hermes-seha-approvals/approvals.py')
            approval_module = importlib.util.module_from_spec(approval_spec)
            approval_spec.loader.exec_module(approval_module)
            approval_module.ApprovalStore(home).import_plan(dict(plan_id='REPORT-PLAN',version=1,
                body='report test only',scope='',metadata={},expires_at=4102444800))
            report_callback = next(h.args[1] for h in handlers if h.args[0] == 'report')
            asyncio.run(report_callback(self.update, self.context))
            self.assertIn('REPORT-PLAN', self.message.sent[-1][0])
            current_home[0] = home / 'other-profile'
            asyncio.run(callback(self.update, self.context))
            self.assertEqual(1, len(canonical.list_tasks()))
            ctx.profile_name = 'other'
            plugin.register(ctx)
            self.assertEqual(1, len(factories))
    def test_real_store_is_shared_across_native_instances(self):
        from seha_ops.store import Store
        canonical = Store(Path(self.tmp.name) / 'canonical/operations.sqlite3')
        self.ops = Operations(canonical, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
        self.command('addtask', {'title':'real task','waiting_on':'Fayaa'})
        web_read = Store(canonical.path)
        row = web_read.list_tasks()[0]
        self.assertEqual('real task', row['title'])
        self.command('taskupdate', {'id':row['id'],'revision':1,'changes':{'status':'done'}})
        self.assertEqual('todo', web_read.get_task(row['id'])['status'])
        self.command('taskupdate', {'id':row['id'],'revision':1,'changes':{'status':'done','evidence':'verified-output'}})
        self.assertEqual('done', web_read.get_task(row['id'])['status'])
    def test_real_ledger_callback_report_and_authenticated_web_read_agree(self):
        from seha_ops.store import Store
        from seha_ops.web import make_server
        from threading import Thread
        from urllib.request import Request, urlopen
        import secrets
        canonical = Store(Path(self.tmp.name) / 'shared/operations.sqlite3')
        self.ops = Operations(canonical, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
        self.command('expense', {'vendor':'host','invoice_id':'native-i1','amount':'11.01','currency':'SAR'})
        expense_id = canonical.list_expenses()[0]['id']
        self.command('confirmexpense', {'expense_id':expense_id,'payer':'Fayaa','paid_on':'2026-10-16','evidence':'receipt'})
        self.click_proposal()
        self.command('reimburse', {'from_founder':'Dab','to_founder':'Fayaa','amount':'5.505','currency':'SAR',
                                  'paid_on':'2026-10-16','evidence':'transfer receipt','reference':'native-r1'})
        self.click_proposal()
        self.command('report')
        self.assertIn('11.01', self.message.sent[-1][0])
        tokens = {founder:secrets.token_urlsafe(32) for founder in FOUNDERS}
        server = make_server(Store(canonical.path), tokens)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            request = Request('http://127.0.0.1:' + str(server.server_port) + '/api/state',
                              headers={'Authorization':'Bearer ' + tokens[7123797904]})
            with urlopen(request, timeout=3) as response:
                result = json.load(response)
            self.assertTrue(result['expenses'][0]['payment_confirmed'])
            self.assertEqual('5.505', result['reimbursements'][0]['amount'])
            self.assertEqual('0', result['summary']['currencies']['SAR']['balance_dab_to_fayaa'])
            self.assertEqual(7123797904, result['expenses'][0]['confirmed_by'])
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=3)

    def test_bad_money_receipt_and_oversize_proposal_never_attach_controls(self):
        self.command('expense', {'vendor':'host','invoice_id':'i1','amount':'11.01','currency':'SAR'})
        payload = {'expense_id':'expense-1','payer':'Fayaa','paid_on':'2026-10-16','evidence':'x'*4000}
        self.command('confirmexpense', payload)
        with self.ops.db() as db:
            self.assertEqual(0, db.execute('SELECT COUNT(*) FROM ops_telegram_proposals').fetchone()[0])
        original = self.message.reply_text
        async def bad_receipt(text, **kw):
            sent = await original(text, **kw)
            sent.from_user.id = 2
            return sent
        self.message.reply_text = bad_receipt
        payload['evidence'] = 'receipt'
        self.command('confirmexpense', payload)
        with self.ops.db() as db:
            self.assertEqual(0, db.execute('SELECT COUNT(*) FROM ops_telegram_proposals').fetchone()[0])
        self.assertFalse(self.store.expenses[0]['payment_confirmed'])
    def test_menu_delegates_original_native_update_without_impersonation(self):
        seen = []
        async def route(update, context):
            seen.append((update, context, update.callback_query.from_user.id))
        self.ops.route_resolver = lambda name: route if name in ('votes','plans') else None
        query = NS(message=self.message, from_user=NS(id=555,is_bot=False),
                   data='seha_ops:votes', answer=lambda **kw: asyncio.sleep(0))
        native_update = NS(callback_query=query, effective_message=self.message, effective_user=query.from_user)
        asyncio.run(self.ops.callback(native_update, self.context))
        self.assertEqual([(native_update,self.context,555)], seen)
        query.data = 'seha_ops:plans'
        asyncio.run(self.ops.callback(native_update, self.context))
        self.assertEqual(1, len(seen))
        query.from_user.id = 7123797904
        asyncio.run(self.ops.callback(native_update, self.context))
        self.assertEqual((native_update,self.context,7123797904), seen[-1])
    def test_failing_optional_route_is_safe_and_actionable(self):
        async def broken(update, context):
            raise RuntimeError('secret API token')
        self.ops.route_resolver = lambda name: broken
        query = NS(message=self.message, from_user=NS(id=555,is_bot=False),
                   data='seha_ops:votes', answer=lambda **kw: asyncio.sleep(0))
        update = NS(callback_query=query, effective_message=self.message, effective_user=query.from_user)
        asyncio.run(self.ops.callback(update, self.context))
        self.assertIn('/votes', self.text())
        self.assertNotIn('secret', self.text())
    def test_incomplete_actors_and_non_string_callbacks_fail_closed(self):
        for actor in (None, NS(), NS(id=7123797904), NS(id=True,is_bot=False), NS(id=7123797904,is_bot=True)):
            self.update.effective_user = actor
            self.command('addtask', {'title':'forbidden'})
        self.assertEqual([], self.store.tasks)
        query = NS(message=self.message, from_user=NS(id=7123797904,is_bot=False), data=None,
                   answer=lambda **kw: asyncio.sleep(0))
        self.update.callback_query = query
        asyncio.run(self.ops.callback(self.update, self.context))
        self.assertEqual([], self.store.tasks)
    def test_interrupted_event_blocks_fresh_proposal_after_restart(self):
        """Synthetic native Updates and fault injection only; no payment/Telegram receipt."""
        from seha_ops.store import Store
        from unittest.mock import patch
        for kind in ('confirmexpense', 'reimburse'):
            for failure, state in ((SystemExit, 'processing'), (RuntimeError, 'uncertain')):
                with self.subTest(kind=kind, state=state), tempfile.TemporaryDirectory() as directory:
                    self.store = Store(Path(directory) / 'operations.sqlite3')
                    self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
                    self.message = Message()
                    self.update.effective_message = self.message
                    self.update.effective_user.id = 7123797904
                    if kind == 'confirmexpense':
                        invoice = self.store.add_expense(7123797904, vendor='offline fixture', invoice_id='held', amount='11.01', currency='SAR')
                        payload = dict(expense_id=invoice['id'], payer='Fayaa', paid_on='2026-10-16', evidence='offline fixture only')
                        method = 'confirm_expense'
                    else:
                        payload = dict(from_founder='Dab', to_founder='Fayaa', amount='5.505', currency='SAR',
                                       paid_on='2026-10-16', evidence='offline fixture only', reference='  Held-STRASSE  ')
                        method = 'add_reimbursement'
                    self.command(kind, payload)
                    original_card = self.message.sent[-1][2]
                    original_data = original_card.markup[0][0].callback_data
                    with patch.object(self.store, method, side_effect=failure('offline injected interruption')) as mutation:
                        if failure is SystemExit:
                            with self.assertRaises(SystemExit):
                                self.click_proposal(card=original_card, data=original_data)
                        else:
                            self.click_proposal(card=original_card, data=original_data)
                        self.assertEqual(1, mutation.call_count)
                    with self.ops.db() as db:
                        before = [dict(row) for row in db.execute('SELECT * FROM ops_telegram_proposals')]
                    self.assertEqual([state], [row['state'] for row in before])
                    self.assertEqual([], self.store.list_reimbursements())
                    if kind == 'confirmexpense':
                        self.assertFalse(self.store.list_expenses()[0]['payment_confirmed'])
                    # Reopen both layers, advance past expiry and use the other founder.
                    self.store = Store(self.store.path)
                    self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows,
                                          clock=lambda: before[0]['expires'] + 1)
                    self.update.effective_user.id = 242367638
                    retry_payload = dict(payload, evidence='changed offline fixture')
                    if kind == 'reimburse':
                        retry_payload['reference'] = 'held-straße'
                    with patch.object(self.store, method, wraps=getattr(self.store, method)) as retried:
                        self.command(kind, retry_payload)
                        fresh = self.message.sent[-1][2]
                        if fresh.markup:
                            self.click_proposal(actor=242367638, card=fresh)
                        self.click_proposal(card=original_card, data=original_data)
                        self.assertEqual(0, retried.call_count, 'held logical event must not reach the ledger under a fresh nonce')
                    self.assertIsNone(fresh.markup)
                    self.assertIn('/expenses', self.message.sent[-1][0])
                    self.assertIn('مراجعة', self.message.sent[-1][0])
                    self.assertNotIn('حُفظ تأكيد الدفع', '\n'.join(text for text, _, _ in fresh.sent))
                    with self.ops.db() as db:
                        self.assertEqual(before, [dict(row) for row in db.execute('SELECT * FROM ops_telegram_proposals')])
                    self.assertEqual([], self.store.list_reimbursements())
                    if kind == 'confirmexpense':
                        self.assertFalse(self.store.list_expenses()[0]['payment_confirmed'])

    def test_existing_pending_card_cannot_bypass_any_older_event_hold(self):
        """Pre-fix journal histories are offline SQLite fixtures, not human consent."""
        from seha_ops.store import Store
        from unittest.mock import patch
        for kind in ('confirmexpense', 'reimburse'):
            for state in ('processing', 'uncertain'):
                with self.subTest(kind=kind, state=state), tempfile.TemporaryDirectory() as directory:
                    self.store = Store(Path(directory) / 'operations.sqlite3')
                    self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
                    self.message = Message()
                    self.update.effective_message = self.message
                    self.update.effective_user.id = 7123797904
                    if kind == 'confirmexpense':
                        invoice = self.store.add_expense(7123797904, vendor='offline fixture', invoice_id='legacy-held', amount='11.01', currency='SAR')
                        payload = dict(expense_id=invoice['id'], payer='Fayaa', paid_on='2026-10-16', evidence='offline fixture only')
                        other_payload = dict(payload, expense_id='different-invoice')
                        method = 'confirm_expense'
                    else:
                        payload = dict(from_founder='Dab', to_founder='Fayaa', amount='5.505', currency='SAR',
                                       paid_on='2026-10-16', evidence='offline fixture only', reference=' held-STRASSE ')
                        other_payload = dict(payload, reference='different-reference')
                        method = 'add_reimbursement'
                    # The current native fixture card represents a still-pending pre-fix intent.
                    self.command(kind, payload)
                    card = self.message.sent[-1][2]
                    data = card.markup[0][0].callback_data
                    nonce = data.split(':')[1]
                    with self.ops.db() as db:
                        pending = dict(db.execute('SELECT * FROM ops_telegram_proposals WHERE nonce=?', (nonce,)).fetchone())
                        db.execute('DELETE FROM ops_telegram_proposals WHERE nonce=?', (nonce,))
                        held_payload = dict(payload)
                        if kind == 'reimburse':
                            held_payload['reference'] = 'HELD-straße'
                        # Several histories deliberately mask the held row from latest-only checks.
                        fixtures = [dict(pending, nonce='a'*24, payload=self.ops.frozen(held_payload), state=state,
                                         actor=242367638, message=100, expires=0, callback_id='offline-held'),
                                    dict(pending, nonce='b'*24, payload=self.ops.frozen(other_payload), state=state,
                                         message=101, callback_id='offline-other'),
                                    dict(pending, nonce='c'*24, state='cancelled', message=102, callback_id='offline-cancelled'),
                                    pending]
                        for row in fixtures:
                            db.execute('INSERT INTO ops_telegram_proposals VALUES (:nonce,:kind,:payload,:snapshot,:actor,:chat,:message,:bot,:expires,:state,:callback_id)', row)
                        before = [dict(row) for row in db.execute('SELECT * FROM ops_telegram_proposals ORDER BY rowid')]
                    self.store = Store(self.store.path)
                    self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
                    with patch.object(self.store, method, wraps=getattr(self.store, method)) as mutation:
                        self.click_proposal(card=card, data=data)
                        self.assertEqual(0, mutation.call_count)
                    self.assertIn('/expenses', card.sent[-1][0])
                    self.assertIn('مراجعة', card.sent[-1][0])
                    self.assertNotIn('حُفظ تأكيد الدفع', '\n'.join(text for text, _, _ in card.sent))
                    with self.ops.db() as db:
                        self.assertEqual(before, [dict(row) for row in db.execute('SELECT * FROM ops_telegram_proposals ORDER BY rowid')])
                    # Proposal creation must likewise inspect all history before supersession.
                    self.command(kind, payload)
                    self.assertIsNone(self.message.sent[-1][2].markup)
                    self.assertIn('مراجعة', self.message.sent[-1][0])
                    with self.ops.db() as db:
                        self.assertEqual(before, [dict(row) for row in db.execute('SELECT * FROM ops_telegram_proposals ORDER BY rowid')])
                    self.assertEqual([], self.store.list_reimbursements())
                    if kind == 'confirmexpense':
                        self.assertFalse(self.store.list_expenses()[0]['payment_confirmed'])
                    self.click_proposal(card=card, data=data, action='cancel')
                    with self.ops.db() as db:
                        self.assertEqual('cancelled', db.execute('SELECT state FROM ops_telegram_proposals WHERE nonce=?', (nonce,)).fetchone()[0])
                        self.assertEqual(state, db.execute('SELECT state FROM ops_telegram_proposals WHERE nonce=?', ('a'*24,)).fetchone()[0])

    def test_held_events_leave_distinct_events_and_pending_lifecycle_available(self):
        from seha_ops.store import Store
        from unittest.mock import patch
        self.store = Store(Path(self.tmp.name) / 'positive/operations.sqlite3')
        self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
        invoices = [self.store.add_expense(7123797904, vendor='offline fixture', invoice_id=invoice_id,
                                         amount='11.01', currency='SAR') for invoice_id in ('held', 'distinct')]
        payment = dict(expense_id=invoices[0]['id'], payer='Fayaa', paid_on='2026-10-16', evidence='offline fixture only')
        reimbursement = dict(from_founder='Dab', to_founder='Fayaa', amount='5.505', currency='SAR',
                             paid_on='2026-10-16', evidence='offline fixture only', reference='held')
        for kind, payload, method in (('confirmexpense', payment, 'confirm_expense'), ('reimburse', reimbursement, 'add_reimbursement')):
            self.command(kind, payload)
            with patch.object(self.store, method, side_effect=RuntimeError('offline uncertainty')):
                self.click_proposal()
        self.store = Store(self.store.path)
        self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
        self.update.effective_user.id = 242367638
        self.command('confirmexpense', dict(payment, expense_id=invoices[1]['id'], payer='Dab'))
        self.click_proposal(actor=242367638)
        self.command('reimburse', dict(reimbursement, reference=' distinct '))
        old = self.message.sent[-1][2]
        self.command('reimburse', dict(reimbursement, reference='DISTINCT', evidence='new offline fixture'))
        current = self.message.sent[-1][2]
        self.click_proposal(actor=242367638, card=old)
        self.assertEqual([], self.store.list_reimbursements())
        self.click_proposal(actor=242367638, card=current, action='cancel')
        self.assertEqual([], self.store.list_reimbursements())
        # Cancelling a genuinely pending intent does not permanently hold that event.
        self.command('reimburse', dict(reimbursement, reference='Distinct', evidence='final offline fixture'))
        self.click_proposal(actor=242367638)
        rows = {row['id']:row for row in self.store.list_expenses()}
        self.assertFalse(rows[invoices[0]['id']]['payment_confirmed'])
        self.assertTrue(rows[invoices[1]['id']]['payment_confirmed'])
        self.assertEqual('Dab', rows[invoices[1]['id']]['payer'])
        self.assertEqual(['Distinct'], [row['reference'] for row in self.store.list_reimbursements()])
        with self.ops.db() as db:
            self.assertEqual(['uncertain', 'uncertain', 'done', 'superseded', 'cancelled', 'done'],
                             [row[0] for row in db.execute('SELECT state FROM ops_telegram_proposals ORDER BY rowid')])

    def test_hold_claimed_while_sending_preview_blocks_pending_insertion(self):
        """Two native controllers interleave only offline synthetic transport."""
        from seha_ops.store import Store
        from unittest.mock import patch
        self.store = Store(Path(self.tmp.name) / 'race/operations.sqlite3')
        self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
        invoice = self.store.add_expense(7123797904, vendor='offline fixture', invoice_id='race', amount='11.01', currency='SAR')
        payload = dict(expense_id=invoice['id'], payer='Fayaa', paid_on='2026-10-16', evidence='offline fixture only')
        self.command('confirmexpense', payload)
        old = self.message.sent[-1][2]
        peer_store = Store(self.store.path)
        peer = Operations(peer_store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
        original_reply = self.message.reply_text
        previews = []
        async def interleaved_reply(text, **kwargs):
            sent = await original_reply(text, **kwargs)
            if text.startswith('تأكيد دفع'):
                previews.append(sent)
                query = NS(message=old, from_user=NS(id=7123797904, is_bot=False),
                           data=old.markup[0][0].callback_data, id='offline-interleaved', answer=lambda **kw: asyncio.sleep(0))
                update = NS(callback_query=query, effective_message=old, effective_user=query.from_user)
                await peer.callback(update, self.context)
            return sent
        self.message.reply_text = interleaved_reply
        self.update.effective_user.id = 242367638
        with patch.object(peer_store, 'confirm_expense', side_effect=RuntimeError('offline uncertainty')) as attempted:
            self.command('confirmexpense', dict(payload, payer='Dab'))
            self.assertEqual(1, attempted.call_count)
        self.assertEqual(1, len(previews))
        self.assertIsNone(previews[0].markup)
        self.assertIn('مراجعة', self.message.sent[-1][0])
        self.assertFalse(self.store.list_expenses()[0]['payment_confirmed'])
        with self.ops.db() as db:
            self.assertEqual(['uncertain'], [row[0] for row in db.execute('SELECT state FROM ops_telegram_proposals')])

    def test_invalid_money_values_issue_no_controls_and_allow_correction(self):
        from seha_ops.store import Store
        cases = {
            'confirmexpense': [('paid_on', '2026-10-160'), ('paid_on', None),
                               ('payer', 'unknown'), ('evidence', ' ')],
            'reimburse': [('paid_on', '2026-10-160'), ('amount', '-1'), ('amount', 5),
                          ('currency', 'INVALID'), ('from_founder', 'unknown'),
                          ('to_founder', 'Dab'), ('evidence', ' '), ('reference', ' ')],
        }
        for kind, invalid in cases.items():
            for field, value in invalid:
                with self.subTest(kind=kind, field=field, value=value), tempfile.TemporaryDirectory() as directory:
                    self.store = Store(Path(directory) / 'operations.sqlite3')
                    self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
                    self.message = Message()
                    self.update.effective_message = self.message
                    invoice = self.store.add_expense(7123797904, vendor='offline fixture', invoice_id='validation', amount='11.01', currency='SAR')
                    payload = (dict(expense_id=invoice['id'], payer='Fayaa', paid_on='2026-10-16', evidence='offline receipt')
                               if kind == 'confirmexpense' else
                               dict(from_founder='Dab', to_founder='Fayaa', amount='5.505', currency='SAR',
                                    paid_on='2026-10-16', evidence='offline receipt', reference='validation'))
                    before = self.store.read_state()
                    self.command(kind, dict(payload, **{field:value}))
                    self.assertTrue(all(child.markup is None for _, _, child in self.message.sent))
                    self.assertEqual(before, self.store.read_state())
                    with self.ops.db() as db:
                        self.assertEqual(0, db.execute('SELECT COUNT(*) FROM ops_telegram_proposals').fetchone()[0])
                        self.assertEqual(1, db.execute('SELECT COUNT(*) FROM audit').fetchone()[0])
                    self.command(kind, payload)
                    card, data = self.click_proposal()
                    self.click_proposal(card=card, data=data)
                    self.store = Store(self.store.path)
                    self.assertEqual(kind == 'confirmexpense', self.store.list_expenses()[0]['payment_confirmed'])
                    self.assertEqual(1 if kind == 'reimburse' else 0, len(self.store.list_reimbursements()))
                    with self.ops.db() as db:
                        self.assertEqual(['done'], [row[0] for row in db.execute('SELECT state FROM ops_telegram_proposals')])
                        self.assertEqual(2, db.execute('SELECT COUNT(*) FROM audit').fetchone()[0])

    def test_legacy_invalid_money_card_is_not_claimed_and_corrected_card_can_complete(self):
        from seha_ops.store import Store
        for kind in ('confirmexpense', 'reimburse'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                self.store = Store(Path(directory) / 'operations.sqlite3')
                self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
                self.message = Message()
                self.update.effective_message = self.message
                invoice = self.store.add_expense(7123797904, vendor='offline fixture', invoice_id='legacy', amount='11.01', currency='SAR')
                payload = (dict(expense_id=invoice['id'], payer='Fayaa', paid_on='2026-10-16', evidence='offline receipt')
                           if kind == 'confirmexpense' else
                           dict(from_founder='Dab', to_founder='Fayaa', amount='5.505', currency='SAR',
                                paid_on='2026-10-16', evidence='offline receipt', reference='legacy'))
                self.command(kind, payload)
                card = self.message.sent[-1][2]
                data = card.markup[0][0].callback_data
                # Model an invalid pending card created by the previous implementation.
                invalid = dict(payload, paid_on='2026-10-160')
                card.text = card.text.replace('2026-10-16', '2026-10-160')
                with self.ops.db() as db:
                    db.execute('UPDATE ops_telegram_proposals SET payload=?', (self.ops.frozen(invalid),))
                before = self.store.read_state()
                self.store = Store(self.store.path)
                self.ops = Operations(self.store, button=lambda text, **kw: NS(text=text, **kw), markup=lambda rows: rows)
                self.click_proposal(card=card, data=data)
                self.assertEqual(before, self.store.read_state())
                with self.ops.db() as db:
                    self.assertEqual(('pending', None), tuple(db.execute('SELECT state,callback_id FROM ops_telegram_proposals').fetchone()))
                    self.assertEqual(1, db.execute('SELECT COUNT(*) FROM audit').fetchone()[0])
                self.command(kind, payload)
                corrected, corrected_data = self.click_proposal()
                self.click_proposal(card=card, data=data)
                self.click_proposal(card=corrected, data=corrected_data)
                with self.ops.db() as db:
                    self.assertEqual(['superseded', 'done'], [row[0] for row in db.execute('SELECT state FROM ops_telegram_proposals ORDER BY rowid')])
                    self.assertEqual(2, db.execute('SELECT COUNT(*) FROM audit').fetchone()[0])
                self.assertEqual(kind == 'confirmexpense', self.store.list_expenses()[0]['payment_confirmed'])
                self.assertEqual(1 if kind == 'reimburse' else 0, len(self.store.list_reimbursements()))

    def test_newer_money_proposal_supersedes_old_details(self):
        self.command('expense', {'vendor':'host','invoice_id':'i1','amount':'11.01','currency':'SAR'})
        payload = {'expense_id':'expense-1','payer':'Fayaa','paid_on':'2026-10-16','evidence':'receipt'}
        self.command('confirmexpense', payload)
        old_card = self.message.sent[-1][2]
        old_data = old_card.markup[0][0].callback_data
        payload['payer'] = 'Dab'
        self.command('confirmexpense', payload)
        current_card = self.message.sent[-1][2]
        current_data = current_card.markup[0][0].callback_data
        self.click_proposal(card=old_card, data=old_data)
        self.assertFalse(self.store.expenses[0]['payment_confirmed'])
        self.click_proposal(card=current_card, data=current_data)
        self.assertEqual('Dab', self.store.expenses[0]['payer'])
        with self.ops.db() as db:
            self.assertEqual(['superseded','done'], [r[0] for r in db.execute('SELECT state FROM ops_telegram_proposals ORDER BY rowid')])


if __name__ == '__main__':
    unittest.main()
