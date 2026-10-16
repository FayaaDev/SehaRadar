import http.client
import json
import secrets
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from seha_ops.store import Store, OpsError
from seha_ops.web import make_server

FAYAA = 7123797904
DAB = 242367638


class WebTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / 'project' / 'ops.sqlite3')
        self.tokens = {FAYAA: secrets.token_urlsafe(32), DAB: secrets.token_urlsafe(32)}
        self.server = make_server(self.store, self.tokens)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, method, path, body=None, token=None, headers=None):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        self.addCleanup(conn.close)
        hdrs = {'Content-Type': 'application/json'}
        if token is not None:
            hdrs['Authorization'] = 'Bearer ' + token
        hdrs.update(headers or {})
        conn.request(method, path, json.dumps(body) if body is not None else None, hdrs)
        response = conn.getresponse()
        data = response.read()
        return response.status, dict(response.getheaders()), data

    def test_http_tasks_share_store_and_enforce_same_origin_json_revision(self):
        token = self.tokens[FAYAA]
        fields = dict(title='<script>alert(1)</script>', due_date='2026-10-20', next_action='Review', plan_id='T02', plan_version='1')
        status, _, data = self.request('POST', '/api/tasks', fields, token)
        self.assertEqual(status, 201)
        task = json.loads(data)
        self.assertEqual(self.store.get_task(task['id']), task)
        status, _, data = self.request('PATCH', '/api/tasks/' + task['id'], {'changes': {'status': 'blocked', 'blocker': 'review', 'waiting_on': 'Dab'}, 'expected_revision': 1}, self.tokens[DAB])
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['updated_by'], DAB)
        self.assertEqual(self.request('PATCH', '/api/tasks/' + task['id'], {'changes': {'status': 'todo'}, 'expected_revision': 1}, token)[0], 409)
        for headers in ({'Origin': 'https://evil.example'}, {'Sec-Fetch-Site': 'cross-site'}, {'Host': 'evil.example'}, {'Content-Type': 'text/plain'}):
            with self.subTest(headers=headers):
                self.assertIn(self.request('POST', '/api/tasks', fields, token, headers)[0], (400, 403, 415))
        self.assertEqual(self.request('POST', '/api/tasks', fields)[0], 401)
        self.assertEqual(len(self.store.list_tasks()), 1)
        origin = 'http://%s:%s' % self.server.server_address
        self.assertEqual(self.request('GET', '/api/state', token=token, headers={'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.request('POST', '/api/tasks', {'title': 'same origin'}, token, {'Origin': origin})[0], 201)
        self.assertEqual(self.request('GET', '/api/state?token=' + token, token=token)[0], 400)
        self.assertEqual(self.request('GET', '/../../.env', token=token)[0], 404)
        self.assertEqual(self.request('OPTIONS', '/api/state', token=token)[0], 405)
        self.assertEqual(self.request('POST', '/api/tasks', [], token)[0], 400)

    def test_monetary_http_writes_require_confirmation_and_never_execute_payments(self):
        token = self.tokens[FAYAA]
        fields = dict(vendor='Host', invoice_id='http-1', amount='10.01', currency='SAR')
        self.assertEqual(self.request('POST', '/api/expenses', fields, token)[0], 400)
        status, _, data = self.request('POST', '/api/expenses', dict(fields, confirm_write=True), token)
        self.assertEqual(status, 201)
        expense = json.loads(data)
        self.assertFalse(expense['payment_confirmed'])
        confirmation = dict(payer='Fayaa', paid_on='2026-10-16', evidence='actual receipt', confirm_write=True)
        status, _, data = self.request('POST', '/api/expenses/' + expense['id'] + '/confirm', confirmation, self.tokens[DAB])
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['confirmed_by'], DAB)
        self.assertEqual(self.request('POST', '/api/expenses', dict(fields, confirm_write=True), token)[0], 409)
        transfer = dict(from_founder='Dab', to_founder='Fayaa', amount='2', currency='SAR', paid_on='2026-10-16', evidence='receipt', reference='http-transfer')
        self.assertEqual(self.request('POST', '/api/reimbursements', transfer, token)[0], 400)
        self.assertEqual(self.request('POST', '/api/reimbursements', dict(transfer, confirm_write=True), token)[0], 201)
        status, _, data = self.request('GET', '/api/state', token=token)
        state = json.loads(data)
        self.assertEqual(state['summary']['currencies']['SAR']['balance_dab_to_fayaa'], '3.005')
        self.assertEqual(len(state['expenses']), 1)
        self.assertEqual(len(state['reimbursements']), 1)
        for route in ('/api/tasks', '/api/expenses', '/api/reimbursements'):
            self.assertEqual(self.request('POST', route, {'actor_id': DAB, 'confirm_write': True}, token)[0], 400)

    def test_http_confirmation_requires_new_payment_fields_not_invoice_source(self):
        token = self.tokens[FAYAA]
        invoice = self.store.add_expense(FAYAA, vendor='Host', invoice_id='source-only',
            amount='10.01', currency='SAR', payer='Fayaa', evidence='invoice source, not payment proof')
        before = self.request('GET', '/api/state', token=token)[2]
        with self.store._connection() as conn:
            audit_before = conn.execute('SELECT count(*) FROM audit').fetchone()[0]
        full = dict(payer='Fayaa', paid_on='2026-10-16', evidence='actual payment receipt')
        attempts = [dict(paid_on='2026-10-16')]
        attempts.extend({k: v for k, v in full.items() if k != missing} for missing in full)
        attempts.extend([dict(full, evidence='  '), {}])
        for fields in attempts:
            with self.subTest(fields=fields):
                status, _, data = self.request('POST', '/api/expenses/' + invoice['id'] + '/confirm',
                    dict(fields, confirm_write=True), token)
                self.assertEqual(status, 400, data)
                self.assertIn('error', json.loads(data))
                self.assertEqual(self.request('GET', '/api/state', token=token)[2], before)
        with self.store._connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM audit').fetchone()[0], audit_before)
        self.assertEqual(self.request('POST', '/api/expenses/' + invoice['id'] + '/confirm',
            dict(full, confirm_write=True), token)[0], 200)

    def test_http_state_is_one_snapshot_during_concurrent_ledger_writes(self):
        from contextlib import contextmanager
        from unittest.mock import patch
        task = self.store.create_task(FAYAA, 'before concurrent write')
        invoice = self.store.add_expense(FAYAA, vendor='Host', invoice_id='snapshot',
            amount='999999999999999999.999999', currency='SAR')
        token = self.tokens[FAYAA]
        before = json.loads(self.request('GET', '/api/state', token=token)[2])
        start, staged, done = threading.Event(), threading.Event(), threading.Event()
        errors = []
        original_connection = self.store._connection

        def write():
            try:
                if not start.wait(3):
                    raise AssertionError('Reader never reached second table')
                self.store.update_task(DAB, task['id'], {'title': 'after concurrent write'}, 1)
                self.store.confirm_expense(DAB, invoice['id'], payer='Fayaa',
                    paid_on='2026-10-16', evidence='actual payment receipt')
                self.store.add_reimbursement(DAB, from_founder='Dab', to_founder='Fayaa',
                    amount='0.000001', currency='SAR', paid_on='2026-10-16',
                    evidence='bank receipt', reference='snapshot-transfer')
            except Exception as exc:
                errors.append(exc)
            finally:
                done.set()

        class ReadConnection:
            def __init__(self, conn):
                self.conn = conn

            def execute(self, sql, *args):
                if 'SELECT data FROM expenses' in sql and not start.is_set():
                    start.set()
                    if not staged.wait(3):
                        raise AssertionError('Writer did not stage its first update')
                    # A rollback-journal reader blocks writer commit: never join it here.
                    done.wait(.2)
                return self.conn.execute(sql, *args)

        @contextmanager
        def coordinated_connection(write=False):
            with original_connection(write=write) as conn:
                yield conn if write else ReadConnection(conn)
                if write:
                    staged.set()  # Before COMMIT, which may wait for the read snapshot.

        writer = threading.Thread(target=write, daemon=True)
        with patch.object(self.store, '_connection', coordinated_connection):
            writer.start()
            try:
                status, _, payload = self.request('GET', '/api/state', token=token)
            finally:
                start.set()
                writer.join(5)
        self.assertFalse(writer.is_alive(), 'Writer must finish after HTTP reader releases snapshot')
        self.assertEqual(errors, [])
        self.assertEqual(status, 200)
        state = json.loads(payload)
        after = json.loads(self.request('GET', '/api/state', token=token)[2])
        self.assertNotEqual(before, after)
        self.assertIn(state, (before, after), 'Tasks and ledger rows must share the same snapshot')
        sar = state['summary']['currencies']['SAR']
        if state['expenses'][0]['payment_confirmed']:
            self.assertEqual(sar['confirmed_total'], '999999999999999999.999999')
            self.assertEqual(sar['balance_dab_to_fayaa'], '499999999999999999.9999985')
            self.assertEqual(len(state['reimbursements']), 1)
        else:
            self.assertEqual(sar['confirmed_total'], '0')
            self.assertEqual(sar['unconfirmed_total'], state['expenses'][0]['amount'])
            self.assertEqual(state['reimbursements'], [])

    def test_rtl_ui_serves_safe_forms_and_explicit_configuration(self):
        from seha_ops.web import tokens_from_env
        with self.assertRaises(OpsError):
            tokens_from_env({})
        configured = tokens_from_env({'SEHA_OPS_FAYAA_BEARER': self.tokens[FAYAA], 'SEHA_OPS_DAB_BEARER': self.tokens[DAB]})
        self.assertEqual(configured, self.tokens)
        status, _, html = self.request('GET', '/')
        self.assertEqual(status, 200)
        for marker in (b'/static/app.js', b'/static/style.css', b'id="login"', b'id="app"'):
            self.assertIn(marker, html)
        status, _, script = self.request('GET', '/static/app.js')
        self.assertEqual(status, 200)
        for forbidden in (b'innerHTML', b'eval(', b'localStorage', b'sessionStorage', b'document.write', b'location.search'):
            self.assertNotIn(forbidden, script)
        for required in (b'Authorization', b'confirm_write', b'expected_revision', b'textContent', b'confirm('):
            self.assertIn(required, script)
        self.assertEqual(self.request('GET', '/static/style.css')[0], 200)
        self.assertEqual(self.request('GET', '/static/../store.py', token=self.tokens[FAYAA])[0], 404)

    @unittest.skipUnless(shutil.which('google-chrome'), 'Chrome available only in owned smoke browser image')
    def test_browser_real_login_forms_conflicts_ledger_and_mobile_layout(self):
        browser = ChromeCDP(self.tmp.name)
        self.addCleanup(browser.close)
        browser.command('Page.enable')
        browser.command('Page.navigate', {'url': 'http://%s:%s/' % self.server.server_address})
        browser.wait("document.readyState === 'complete' && document.getElementById('login') !== null")
        self.assertTrue(browser.js("document.getElementById('app').hidden"))
        self.assertEqual(browser.js("fetch('/api/state').then(r => r.status)"), 401)
        browser.js("document.getElementById('bearer').value='invalid';document.getElementById('login').requestSubmit()")
        browser.wait("document.getElementById('message').textContent.includes('Founder authentication required')")
        self.assertTrue(browser.js("document.getElementById('app').hidden"))
        browser.js("document.getElementById('bearer').value=" + json.dumps(self.tokens[FAYAA]) + ";document.getElementById('login').requestSubmit()")
        browser.wait("!document.getElementById('app').hidden")
        self.assertEqual(browser.js("document.getElementById('bearer').value"), '')
        browser.js("document.getElementById('task-form-title').value='<img src=x onerror=alert(1)>';document.getElementById('task-form').requestSubmit()")
        browser.wait("document.querySelectorAll('#board article').length === 1")
        self.assertEqual(browser.js("document.querySelectorAll('#board img, #board script').length"), 0)
        task = self.store.list_tasks()[0]
        browser.js("document.querySelector('#board article button').click()")
        self.store.update_task(DAB, task['id'], {'next_action': 'concurrent native handler'}, 1)
        browser.js("document.getElementById('task-form-status').value='done';document.getElementById('task-form-evidence').value='smoke proof';document.getElementById('task-form').requestSubmit()")
        browser.wait("document.getElementById('message').textContent.includes('Revision conflict')")
        self.assertEqual(self.store.get_task(task['id'])['status'], 'todo')
        browser.js("document.querySelector('#app > button').click()")
        browser.wait("document.querySelector('#board article').textContent.includes('concurrent native handler')")
        browser.js("document.querySelector('#board article button').click();document.getElementById('task-form-status').value='done';document.getElementById('task-form-evidence').value='smoke proof';document.getElementById('task-form').requestSubmit()")
        browser.wait("document.querySelector('#board [data-status=done] article') !== null")
        def fill(form_id, fields):
            browser.js(''.join('document.getElementById(' + json.dumps(form_id + '-' + key) + ').value=' + json.dumps(value) + ';' for key, value in fields.items()))
        fill('expense-form', dict(vendor='Host', invoice_id='browser-1', amount='0.01', currency='SAR'))
        browser.accept_dialogs = False
        browser.js("document.getElementById('expense-form').requestSubmit()")
        self.assertEqual(self.store.list_expenses(), [])
        browser.accept_dialogs = True
        browser.js("document.getElementById('expense-form').requestSubmit()")
        browser.wait("document.querySelector('[id^=confirm-]') !== null")
        invoice = self.store.list_expenses()[0]
        self.assertFalse(invoice['payment_confirmed'])
        fill('confirm-' + invoice['id'], dict(payer='Fayaa', paid_on='2026-10-16', evidence='receipt'))
        browser.js('document.getElementById(' + json.dumps('confirm-' + invoice['id']) + ').requestSubmit()')
        browser.wait("document.querySelector('[id^=confirm-]') === null")
        fill('reimbursement-form', dict(from_founder='Dab', to_founder='Fayaa', amount='0.01', currency='SAR', paid_on='2026-10-16', evidence='bank receipt', reference='browser-transfer'))
        browser.js("document.getElementById('reimbursement-form').requestSubmit()")
        browser.wait("document.getElementById('ledger').textContent.includes('browser-transfer')")
        self.assertEqual(self.store.expense_summary()['currencies']['SAR']['balance_dab_to_fayaa'], '-0.005')
        for width in (1440, 390):
            browser.command('Emulation.setDeviceMetricsOverride', dict(width=width, height=1000, deviceScaleFactor=1, mobile=width == 390))
            self.assertEqual(browser.js('document.documentElement.dir'), 'rtl')
            self.assertTrue(browser.js('document.documentElement.scrollWidth <= window.innerWidth'))
        self.assertEqual(browser.js('localStorage.length + sessionStorage.length'), 0)
        browser.js("document.querySelector('#app > button').click();document.querySelectorAll('#app > button')[1].click()")
        browser.js('new Promise(resolve => setTimeout(resolve, 200))')
        self.assertTrue(browser.js("document.getElementById('app').hidden && document.getElementById('app').childElementCount === 0"))
        self.assertGreaterEqual(browser.dialogs, 4)
        self.assertIn('0.01', browser.dialog_messages[0])
        self.assertIn('SAR', browser.dialog_messages[0])
        self.assertIn('Host', browser.dialog_messages[0])

    @unittest.skipUnless(shutil.which('google-chrome'), 'Chrome available only in owned smoke browser image')
    def test_browser_refresh_resets_task_edit_identity_with_blank_form(self):
        original = self.store.create_task(FAYAA, 'Task A', executor='Fayaa',
            evidence='keep evidence', next_action='keep next action', plan_id='keep plan')
        browser = ChromeCDP(self.tmp.name)
        self.addCleanup(browser.close)
        browser.command('Page.enable')
        browser.command('Page.navigate', {'url': 'http://%s:%s/' % self.server.server_address})
        browser.wait("document.readyState === 'complete' && document.getElementById('login') !== null")
        browser.js("document.getElementById('bearer').value=" + json.dumps(self.tokens[FAYAA]) + ";document.getElementById('login').requestSubmit()")
        browser.wait("!document.getElementById('app').hidden")
        for trigger in ('refresh', 'ledger'):
            with self.subTest(trigger=trigger):
                browser.js("document.querySelector('[data-task-id=\"" + original['id'] + "\"] button').click();document.getElementById('task-form').dataset.old='yes'")
                if trigger == 'refresh':
                    browser.js("document.querySelector('#app > button').click()")
                else:
                    fields = dict(vendor='Host', invoice_id='refresh-trigger', amount='1', currency='SAR')
                    browser.js(''.join('document.getElementById(' + json.dumps('expense-form-' + key) + ').value=' + json.dumps(value) + ';' for key, value in fields.items()))
                    browser.accept_dialogs = True
                    browser.js("document.getElementById('expense-form').requestSubmit()")
                browser.wait("!document.getElementById('task-form').dataset.old")
                self.assertEqual(browser.js("document.getElementById('task-form-title').value"), '')
                title = 'New task after ' + trigger
                browser.js("document.getElementById('task-form-title').value=" + json.dumps(title) + ";document.getElementById('task-form').requestSubmit()")
                browser.wait("document.getElementById('message').textContent === 'تمت العملية.'")
                self.assertEqual(self.store.get_task(original['id']), original)
                self.assertEqual(sum(task['title'] == title for task in self.store.list_tasks()), 1)

    def test_http_lone_surrogates_are_client_errors_without_task_or_ledger_mutation(self):
        token = self.tokens[FAYAA]
        task = self.store.create_task(FAYAA, 'Valid العربية 😀 task')
        invoice = self.store.add_expense(FAYAA, vendor='Host', invoice_id='unicode',
            amount='10.01', currency='SAR', payer='Fayaa', evidence='invoice source')
        before = self.request('GET', '/api/state', token=token)[2]
        with self.store._connection() as conn:
            audit_before = conn.execute('SELECT count(*) FROM audit').fetchone()[0]
        attempts = [
            ('POST', '/api/tasks', r'{"title":"\ud800"}'),
            ('PATCH', '/api/tasks/' + task['id'], json.dumps(dict(changes={'next_action': '\udfff'}, expected_revision=1))),
            ('POST', '/api/expenses', json.dumps(dict(vendor='\ud800', invoice_id='bad', amount='1', currency='SAR', confirm_write=True))),
            ('POST', '/api/expenses/' + invoice['id'] + '/confirm', json.dumps(dict(payer='Fayaa', paid_on='2026-10-16', evidence='\ud800', confirm_write=True))),
            ('POST', '/api/reimbursements', json.dumps(dict(from_founder='Dab', to_founder='Fayaa', amount='1', currency='SAR', paid_on='2026-10-16', evidence='receipt', reference='\udfff', confirm_write=True))),
        ]
        for method, route, raw in attempts:
            with self.subTest(route=route):
                conn = http.client.HTTPConnection(*self.server.server_address, timeout=5)
                self.addCleanup(conn.close)
                conn.request(method, route, raw, {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
                try:
                    response = conn.getresponse()
                except http.client.HTTPException as exc:
                    self.fail('Invalid Unicode must return a controlled 400, not disconnect: ' + str(exc))
                self.assertEqual(response.status, 400)
                self.assertIn('error', json.loads(response.read()))
                status, _, state = self.request('GET', '/api/state', token=token)
                self.assertEqual(status, 200)
                self.assertEqual(state, before)
        with self.store._connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM audit').fetchone()[0], audit_before)

    def test_malformed_json_and_reserved_keywords_fail_without_losing_server(self):
        token = self.tokens[FAYAA]
        for path, fields in (('/api/expenses', {'self': 'spoof'}), ('/api/reimbursements', {'self': 'spoof'}), ('/api/expenses/' + 'a' * 32 + '/confirm', {'expense_id': 'spoof'})):
            with self.subTest(path=path):
                self.assertEqual(self.request('POST', path, dict(fields, confirm_write=True), token)[0], 400)
        for raw in ('{"title":"one","title":"two"}', '{"title":NaN}', '{invalid}', '"string"'):
            conn = http.client.HTTPConnection(*self.server.server_address, timeout=5)
            self.addCleanup(conn.close)
            conn.request('POST', '/api/tasks', raw, {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
            response = conn.getresponse()
            response.read()
            self.assertEqual(response.status, 400)
        self.assertEqual(self.request('POST', '/api/tasks', {'title': 'x' * 66000}, token)[0], 400)
        self.assertEqual(self.request('GET', '/api/state', token=token)[0], 200)
        self.assertEqual(self.store.list_tasks(), [])

    def test_http_server_reopen_preserves_canonical_state(self):
        token = self.tokens[FAYAA]
        status, _, data = self.request('POST', '/api/tasks', {'title': 'persist across server recreation'}, token)
        self.assertEqual(status, 201)
        task = json.loads(data)
        path = self.store.path
        self.stop()
        self.store = Store(path)
        self.server = make_server(self.store, self.tokens)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        status, _, data = self.request('GET', '/api/state', token=token)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['tasks'], [task])
        import subprocess
        import sys
        output = subprocess.check_output([sys.executable, '-c', 'import json,sys;from seha_ops.store import Store;print(json.dumps(Store(sys.argv[1]).list_tasks()))', path])
        self.assertEqual(json.loads(output), [task])

    def test_auth_is_real_per_founder_and_fails_closed(self):
        for bad in ({}, {FAYAA: 'weak', DAB: self.tokens[DAB]},
                    {FAYAA: self.tokens[FAYAA], DAB: self.tokens[FAYAA]},
                    {FAYAA: 'a' * 50, DAB: self.tokens[DAB]}):
            with self.subTest(bad_keys=list(bad)), self.assertRaises(OpsError):
                make_server(self.store, bad)
        for token in (None, 'wrong'):
            status, headers, data = self.request('GET', '/api/state', token=token)
            self.assertEqual(status, 401)
            self.assertNotIn(b'tasks', data)
            self.assertEqual(headers['Cache-Control'], 'no-store')
        for founder, token in self.tokens.items():
            status, headers, data = self.request('GET', '/api/state', token=token)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(data)['actor_id'], founder)
            self.assertNotIn('Access-Control-Allow-Origin', headers)
            self.assertNotIn('Set-Cookie', headers)
        status, headers, data = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(b'dir="rtl"', data)
        self.assertIn("default-src 'none'", headers['Content-Security-Policy'])
        self.assertNotIn(self.tokens[FAYAA].encode(), data)


class ChromeCDP:
    """Tiny stdlib-only smoke CDP client; never part of the served application."""
    def __init__(self, directory):
        import base64
        import socket
        import subprocess
        import time
        self.counter = 0
        self.accept_dialogs = False
        self.dialogs = 0
        self.dialog_messages = []
        self.profile = Path(directory) / 'chrome'
        self.process = subprocess.Popen(['google-chrome', '--headless=new', '--no-sandbox',
            '--disable-gpu', '--disable-dev-shm-usage', '--no-first-run', '--no-default-browser-check',
            '--remote-debugging-port=0', '--user-data-dir=' + str(self.profile), 'about:blank'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        active = self.profile / 'DevToolsActivePort'
        deadline = time.monotonic() + 15
        while not active.exists():
            if time.monotonic() > deadline or self.process.poll() is not None:
                self.process.terminate()
                self.process.wait()
                raise AssertionError('Smoke Chrome failed to start')
            time.sleep(.05)
        port = int(active.read_text().splitlines()[0])
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
        conn.request('GET', '/json/list')
        targets = json.loads(conn.getresponse().read())
        conn.close()
        target = next(t for t in targets if t['type'] == 'page')
        from urllib.parse import urlsplit
        path = urlsplit(target['webSocketDebuggerUrl']).path
        self.socket = socket.create_connection(('127.0.0.1', port), timeout=10)
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        self.socket.sendall(('GET ' + path + ' HTTP/1.1\r\nHost: 127.0.0.1:' + str(port) + '\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: ' + key + '\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        header = b''
        while not header.endswith(b'\r\n\r\n'):
            header += self.socket.recv(1)
        if not header.startswith(b'HTTP/1.1 101'):
            raise AssertionError('Smoke CDP websocket handshake failed')

    def close(self):
        self.socket.close()
        self.process.terminate()
        self.process.wait(timeout=10)

    def _send(self, method, params):
        import struct
        self.counter += 1
        payload = json.dumps(dict(id=self.counter, method=method, params=params)).encode()
        length = len(payload)
        header = bytes([0x81, 0x80 | length]) if length < 126 else bytes([0x81, 0x80 | 126]) + struct.pack('!H', length)
        mask = secrets.token_bytes(4)
        self.socket.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        return self.counter

    def _exact(self, length):
        result = b''
        while len(result) < length:
            data = self.socket.recv(length - len(result))
            if not data:
                raise AssertionError('CDP disconnected')
            result += data
        return result

    def command(self, method, params=None):
        import struct
        identity = self._send(method, params or {})
        while True:
            opcode, length = self._exact(2)
            length &= 127
            if length == 126:
                length = struct.unpack('!H', self._exact(2))[0]
            elif length == 127:
                length = struct.unpack('!Q', self._exact(8))[0]
            payload = self._exact(length)
            if opcode & 15 == 8:
                raise AssertionError('CDP closed')
            result = json.loads(payload)
            if result.get('method') == 'Page.javascriptDialogOpening':
                self.dialogs += 1
                self.dialog_messages.append(result['params']['message'])
                self._send('Page.handleJavaScriptDialog', {'accept': self.accept_dialogs})
            if result.get('id') == identity:
                if 'error' in result:
                    raise AssertionError(result['error'])
                return result.get('result', {})

    def js(self, expression):
        result = self.command('Runtime.evaluate', dict(expression=expression, awaitPromise=True, returnByValue=True))
        if 'exceptionDetails' in result:
            raise AssertionError(result['exceptionDetails'].get('text', 'JavaScript exception'))
        return result.get('result', {}).get('value')

    def wait(self, expression):
        import time
        deadline = time.monotonic() + 8
        while not self.js(expression):
            if time.monotonic() > deadline:
                raise AssertionError('Timed out waiting for browser condition: ' + expression)
            time.sleep(.03)
