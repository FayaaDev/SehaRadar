"""Report contract; all records are explicit test fixtures, never project progress."""
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import sys
import unittest
import tempfile
from types import SimpleNamespace

PATH = Path(__file__).resolve().parents[1] / 'seha_ops' / 'reports.py'
if PATH.exists():
    spec = importlib.util.spec_from_file_location('ops_reports_under_test', PATH)
    assert spec is not None and spec.loader is not None
    reports = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = reports
    spec.loader.exec_module(reports)
else:
    reports = SimpleNamespace()

class TestStore:
    def list_tasks(self, waiting_on=None):
        return [dict(id='OPS-1',title='مهمة اختبار فقط',status='blocked',executor='seha-bot',
                     reviewer='Fayaa + Dab',priority='high',due_date='2026-10-15',
                     dependencies=[],blocker='بانتظار صلاحية',waiting_on='Fayaa',
                     next_action='قرار المراجع',evidence='',revision=1),
                dict(id='OPS-2',title='مثال إنجاز متحقق',status='done',executor='seha-bot',
                     reviewer='Fayaa + Dab',priority='normal',due_date=None,dependencies=[],
                     blocker='',waiting_on='',next_action='',evidence='fixture: test passed',revision=2)]
    def expense_summary(self):
        return {'coverage':'recorded_only', 'currencies':{'USD':{
            'confirmed_total':'0', 'unconfirmed_total':'10.46',
            'paid_by':{'Fayaa':'0','Dab':'0'}, 'balance_dab_to_fayaa':'0'}}}

class RenderTests(unittest.TestCase):
    def test_actual_tasks_blocker_evidence_and_recorded_only_money(self):
        self.assertTrue(callable(getattr(reports,'render_report',None)), 'report renderer is missing')
        text=reports.render_report(TestStore(),now=datetime(2026,10,16,7,tzinfo=timezone.utc))
        for value in ('2026-10-16','Asia/Riyadh','OPS-1','Fayaa','قرار المراجع','fixture: test passed','10.46','USD','السجل فقط'):
            self.assertIn(value,text)
        self.assertIn('متأخر',text)
        self.assertIn('غير متاح',text)
        self.assertNotIn('التكلفة صفر',text)

class DeliveryTests(unittest.TestCase):
    def test_once_per_riyadh_date_survives_process_reopen(self):
        self.assertTrue(callable(getattr(reports,'DeliveryJournal',None)), 'delivery journal is missing')
        with tempfile.TemporaryDirectory() as home:
            calls=[]
            def sender(text):
                calls.append(text)
                return {'chat_id':reports.CHAT_ID,'bot_id':reports.BOT_ID,'message_id':len(calls),'text':text}
            path=Path(home)/'reports.sqlite3'
            first=reports.DeliveryJournal(path).send('2026-10-16','تقرير اختبار',sender)
            second=reports.DeliveryJournal(path).send('2026-10-16','تقرير تغير بعد الإرسال',sender)
            self.assertEqual(first['state'],'sent')
            self.assertEqual(second['state'],'sent')
            self.assertEqual(calls,['تقرير اختبار'])
            self.assertEqual(second['receipts'][0]['message_id'],1)

    def test_timeout_is_held_and_never_resends_or_leaks_exception(self):
        with tempfile.TemporaryDirectory() as home:
            calls=[]
            def sender(text):
                calls.append(text)
                raise TimeoutError('private-token-must-not-leak')
            journal=reports.DeliveryJournal(Path(home)/'reports.sqlite3')
            try:
                result=journal.send('2026-10-16','تقرير',sender)
            except Exception:
                self.fail('transport uncertainty must be recorded and sanitized')
            self.assertEqual(result['state'],'uncertain')
            self.assertNotIn('private-token',str(result))
            journal.send('2026-10-16','تقرير',sender)
            self.assertEqual(len(calls),1)

    def test_mismatched_telegram_receipt_is_uncertain_not_success(self):
        for change in ({'bot_id':123},{'chat_id':-1},{'message_id':True},{'message_id':0},{'text':'changed'}):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as home:
                receipt={'chat_id':reports.CHAT_ID,'bot_id':reports.BOT_ID,'message_id':4,'text':'تقرير'}
                receipt.update(change)
                journal=reports.DeliveryJournal(Path(home)/'r.sqlite3')
                result=journal.send('2026-10-16','تقرير',lambda text:receipt)
                self.assertEqual(result['state'],'uncertain')
                self.assertEqual(result['receipts'],[])

    def test_long_unicode_report_is_losslessly_chunked_and_delivered_once(self):
        text=('صحة 🫡\n'*1000)
        with tempfile.TemporaryDirectory() as home:
            calls=[]
            def sender(part):
                self.assertLessEqual(len(part.encode('utf-16-le'))//2,3800)
                calls.append(part)
                return {'chat_id':reports.CHAT_ID,'bot_id':reports.BOT_ID,'message_id':len(calls),'text':part}
            journal=reports.DeliveryJournal(Path(home)/'r.sqlite3')
            result=journal.send('2026-10-16',text,sender)
            self.assertEqual(result['state'],'sent')
            self.assertGreater(len(calls),1)
            self.assertEqual(''.join(calls),text)
            journal.send('2026-10-16',text,sender)
            self.assertEqual(len(calls),len(result['receipts']))

    def test_partial_send_failure_keeps_prior_receipt_and_blocks_replay(self):
        with tempfile.TemporaryDirectory() as home:
            calls=[]
            def sender(text):
                calls.append(text)
                if len(calls)==2: raise TimeoutError('fixture')
                return {'chat_id':reports.CHAT_ID,'bot_id':reports.BOT_ID,'message_id':1,'text':text}
            journal=reports.DeliveryJournal(Path(home)/'r.sqlite3')
            result=journal.send('2026-10-16','x'*9000,sender)
            self.assertEqual(result['state'],'uncertain')
            self.assertEqual(len(result['receipts']),1)
            journal.send('2026-10-16','x'*9000,sender)
            self.assertEqual(len(calls),2)

    def test_concurrent_ticks_claim_only_one_send(self):
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as home:
            path=Path(home)/'r.sqlite3'
            reports.DeliveryJournal(path)
            calls=[]
            def sender(text):
                calls.append(text)
                return {'chat_id':reports.CHAT_ID,'bot_id':reports.BOT_ID,'message_id':1,'text':text}
            def tick(_): return reports.DeliveryJournal(path).send('2026-10-16','report',sender)
            with ThreadPoolExecutor(max_workers=8) as pool: list(pool.map(tick,range(12)))
            self.assertEqual(calls,['report'])
            self.assertEqual(reports.DeliveryJournal(path).get('2026-10-16')['state'],'sent')

    def test_process_crash_barrier_is_not_retried(self):
        with tempfile.TemporaryDirectory() as home:
            journal=reports.DeliveryJournal(Path(home)/'r.sqlite3')
            def sender(text): raise KeyboardInterrupt()
            with self.assertRaises(KeyboardInterrupt): journal.send('2026-10-16','report',sender)
            result=journal.send('2026-10-16','report',lambda text:self.fail('blind resend after crash'))
            self.assertEqual(result['state'],'sending')

class ScheduleTests(unittest.TestCase):
    def test_daily_riyadh_guard_and_duplicate_tick(self):
        self.assertTrue(callable(getattr(reports,'run_scheduled',None)), 'Riyadh schedule guard missing')
        with tempfile.TemporaryDirectory() as home:
            journal=reports.DeliveryJournal(Path(home)/'r.sqlite3')
            calls=[]
            def sender(text):
                calls.append(text)
                return {'chat_id':reports.CHAT_ID,'bot_id':reports.BOT_ID,'message_id':len(calls),'text':text}
            run=lambda now:reports.run_scheduled(TestStore(),journal,sender,now=now)
            self.assertEqual(run(datetime(2026,10,16,6,59,tzinfo=timezone.utc))['state'],'not_due')
            self.assertEqual(run(datetime(2026,10,16,7,tzinfo=timezone.utc))['state'],'sent')
            self.assertEqual(run(datetime(2026,10,16,7,tzinfo=timezone.utc))['state'],'sent')
            self.assertEqual(len(calls),1)
            self.assertEqual(run(datetime(2026,10,16,7,1,tzinfo=timezone.utc))['state'],'not_due')
            self.assertEqual(run(datetime(2026,10,17,7,tzinfo=timezone.utc))['state'],'sent')
            self.assertEqual(len(calls),2)

class ApprovalReadTests(unittest.TestCase):
    def test_reads_latest_native_ballots_readonly_without_granting_authority(self):
        self.assertTrue(callable(getattr(reports,'read_approval_lines',None)), 'native approval reader missing')
        import sqlite3
        with tempfile.TemporaryDirectory() as home:
            path=Path(home)/'approvals.sqlite3'
            with sqlite3.connect(path) as db:
                db.executescript('CREATE TABLE plans(plan_id TEXT,version INTEGER,expires_at REAL);'
                                 'CREATE TABLE votes(plan_id TEXT,version INTEGER,founder_id INTEGER,action TEXT);')
                db.execute('INSERT INTO plans VALUES (?,?,?)',('SR-OPS-003',7,9999999999))
                db.execute('INSERT INTO votes VALUES (?,?,?,?)',('SR-OPS-003',7,7123797904,'approve_ahmad'))
            before=path.read_bytes()
            text='\n'.join(reports.read_approval_lines(path,now=datetime(2026,10,16,tzinfo=timezone.utc)))
            self.assertIn('Dab',text)
            self.assertIn('Fayaa',text)
            self.assertIn('بانتظار',text)
            self.assertIn('ليس تفويض',text)
            self.assertEqual(before,path.read_bytes())

class SenderTests(unittest.TestCase):
    def test_sender_has_fixed_target_no_parse_mode_and_verifiable_receipt(self):
        self.assertTrue(callable(getattr(reports,'TelegramSender',None)), 'scoped report sender missing')
        import io, json
        class Reply(io.BytesIO): status=200
        class Opener:
            def open(self, request, timeout):
                self.payload=json.loads(request.data)
                self.url=request.full_url
                return Reply(json.dumps({'ok':True,'result':{'chat':{'id':reports.CHAT_ID},
                    'from':{'id':reports.BOT_ID,'is_bot':True},'message_id':88,'text':'تقرير'}}).encode())
        opener=Opener()
        sender=reports.TelegramSender(str(reports.BOT_ID)+':'+('fixture_'*5),opener=opener)
        receipt=sender('تقرير')
        self.assertEqual(receipt,{'chat_id':reports.CHAT_ID,'bot_id':reports.BOT_ID,'message_id':88,'text':'تقرير'})
        self.assertEqual(opener.payload['chat_id'],reports.CHAT_ID)
        self.assertNotIn('parse_mode',opener.payload)
        self.assertTrue(opener.url.startswith('https://api.telegram.org/bot'))

    def test_sender_transport_failures_are_sanitized_and_redirects_disabled(self):
        import io, traceback
        from urllib.error import HTTPError
        token=str(reports.BOT_ID)+':'+('fixture_'*5)
        class Reply(io.BytesIO): status=200
        class Opener:
            def __init__(self, raw=None, redirect=False): self.raw,self.redirect=raw,redirect
            def open(self, request, timeout):
                if self.redirect:
                    raise HTTPError(request.full_url,302,'fixture-private-secret',{'Location':'https://untrusted.invalid'},None)
                return Reply(self.raw)
        for raw in (b'not-json',b'{"ok":false}',b'{"ok":true,"result":null}',b'{"ok":true,"result":{"from":{"is_bot":false}}}'):
            with self.subTest(raw=raw),self.assertRaises(ValueError) as caught:
                reports.TelegramSender(token,opener=Opener(raw))('report')
            self.assertEqual(str(caught.exception),'report transport unconfirmed; inspect durable journal')
        try: reports.TelegramSender(token,opener=Opener(redirect=True))('report')
        except ValueError as exc:
            rendered=''.join(traceback.format_exception(exc))
            self.assertNotIn('fixture-private-secret',rendered)
            self.assertNotIn(token,rendered)
        else: self.fail('redirect must be rejected')
        real=reports.TelegramSender(token)
        handlers=[item for item in real._opener.handlers if isinstance(item,reports.NoRedirect)]
        self.assertEqual(len(handlers),1)
        self.assertIsNone(handlers[0].redirect_request(None,None,302,'fixture',{},'https://untrusted.invalid'))

class CredentialScopeTests(unittest.TestCase):
    def test_only_exact_profile_credential_no_process_fallback(self):
        self.assertTrue(callable(getattr(reports,'load_scoped_token',None)), 'profile-scoped credential resolver missing')
        from unittest.mock import patch as mock_patch
        import types, os
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)/'seha-bot'; home.mkdir()
            token=str(reports.BOT_ID)+':'+('fixture_'*5)
            agent=types.ModuleType('agent'); agent.__path__=[]
            scope=SimpleNamespace(current_secret_scope=lambda:{'TELEGRAM_BOT_TOKEN':token},
                current_secret_scope_home=lambda:str(home),get_secret=lambda key:token,
                load_env_file=lambda path:{})
            constants=SimpleNamespace(get_hermes_home=lambda:home)
            with mock_patch.dict(sys.modules,{'agent':agent,'agent.secret_scope':scope,'hermes_constants':constants}):
                self.assertEqual(reports.load_scoped_token(home),token)
                scope.current_secret_scope_home=lambda:str(home.parent/'other-profile')
                with self.assertRaises(ValueError): reports.load_scoped_token(home)
                scope.current_secret_scope=lambda:None
                with mock_patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':token}):
                    with self.assertRaises(ValueError): reports.load_scoped_token(home)

class CLIGuardTests(unittest.TestCase):
    def test_disabled_scheduler_is_silent_without_importing_store_or_credentials(self):
        self.assertTrue(callable(getattr(reports,'main',None)), 'scheduler entrypoint missing')
        from unittest.mock import patch as mock_patch
        from contextlib import redirect_stdout, redirect_stderr
        import io, os
        stdout,stderr=io.StringIO(),io.StringIO()
        with mock_patch.dict(os.environ,{'SEHA_OPS_REPORTS_ENABLED':'0'}),redirect_stdout(stdout),redirect_stderr(stderr):
            self.assertEqual(reports.main(['--send-scheduled']),0)
        self.assertEqual(stdout.getvalue(),'')
        self.assertEqual(stderr.getvalue(),'')

if __name__=='__main__': unittest.main()
