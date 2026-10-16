import os
import tempfile
import unittest

from seha_ops.store import Store, OpsError

FAYAA = 7123797904
DAB = 242367638


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'project', 'operations.sqlite3')
        self.store = Store(self.path)

    def test_task_validation_dependencies_completion_and_revision_fencing(self):
        first = self.store.create_task(FAYAA, 'first')
        second = self.store.create_task(DAB, 'second', dependencies=[first['id']], due_date='2026-10-20')
        for fields in ({'status': 'invented'}, {'title': ''}, {'title': 'x' * 241},
                       {'due_date': '2026-02-30'}, {'revision': 20}, {'executor': []},
                       {'dependencies': ['missing']}, {'status': 'done'}, {'unknown': 'x'},
                       {'dependencies': [first['id'], first['id']]}):
            with self.subTest(fields=fields), self.assertRaises(OpsError):
                self.store.create_task(FAYAA, 'invalid', **{k: v for k, v in fields.items() if k != 'title'}) if 'title' not in fields else self.store.create_task(FAYAA, fields['title'])
        with self.assertRaises(OpsError):
            self.store.update_task(FAYAA, first['id'], {'dependencies': [second['id']]}, 1)
        changed = self.store.update_task(DAB, first['id'], {'status': 'done', 'evidence': 'smoke log', 'waiting_on': 'Fayaa'}, 1)
        self.assertEqual(changed['revision'], 2)
        self.assertEqual(changed['updated_by'], DAB)
        self.assertEqual(self.store.list_tasks(waiting_on='Fayaa'), [changed])
        with self.assertRaises(OpsError):
            self.store.update_task(FAYAA, first['id'], {'title': 'lost write'}, 1)
        with self.assertRaises(OpsError):
            self.store.update_task(FAYAA, first['id'], {'created_by': DAB}, 2)
        with self.assertRaises(OpsError):
            self.store.update_task(FAYAA, first['id'], {'evidence': ''}, 2)
        self.assertEqual(self.store.get_task(first['id']), changed)

    def test_invoice_is_unconfirmed_and_deduplicated_after_reopen(self):
        invoice = self.store.add_expense(FAYAA, vendor='Hosting', invoice_id='inv-1', amount='10.01', currency='SAR')
        self.assertFalse(invoice['payment_confirmed'])
        self.assertIsNone(invoice['payer'])
        self.assertEqual(Store(self.path).list_expenses(), [invoice])
        self.assertEqual(invoice['created_by'], FAYAA)
        with self.assertRaises(OpsError):
            Store(self.path).add_expense(DAB, vendor=' hosting ', invoice_id='INV-1', amount='20', currency='SAR')
        for fields in ({'amount': 'NaN'}, {'amount': 'Infinity'}, {'amount': '-1'}, {'amount': 1.0},
                       {'currency': 'sar'}, {'vendor': ''}, {'payment_confirmed': 'true'},
                       {'payment_confirmed': True}, {'amount': '1e2'}, {'amount': '0'},
                       {'payer': 'other'}, {'paid_on': '2026-10-16'}, {'unknown': 1}):
            args = dict(vendor='other', invoice_id='inv-2', amount='5.00', currency='USD')
            args.update(fields)
            with self.subTest(fields=fields), self.assertRaises(OpsError):
                self.store.add_expense(DAB, **args)

    def test_confirmation_is_explicit_once_and_summary_keeps_half_cents(self):
        expense = self.store.add_expense(FAYAA, vendor='Host', invoice_id='a', amount='10.01', currency='SAR')
        summary = self.store.expense_summary()
        self.assertTrue(summary['recorded_only'])
        self.assertIn('incomplete', summary['coverage'])
        self.assertEqual(summary['currencies']['SAR']['unconfirmed_total'], '10.01')
        self.assertEqual(summary['currencies']['SAR']['confirmed_total'], '0')
        with self.assertRaises(OpsError):
            self.store.confirm_expense(DAB, expense['id'], payer='Fayaa', paid_on='2026-10-16')
        confirmed = self.store.confirm_expense(DAB, expense['id'], payer='Fayaa', paid_on='2026-10-16', evidence='receipt 1')
        self.assertEqual(confirmed['confirmed_by'], DAB)
        self.assertEqual(confirmed['revision'], 2)
        with self.assertRaises(OpsError):
            self.store.confirm_expense(FAYAA, expense['id'], payer='Dab', paid_on='2026-10-16', evidence='other')
        data = Store(self.path).expense_summary()['currencies']['SAR']
        self.assertEqual(data['paid_by'], {'Fayaa': '10.01', 'Dab': '0'})
        self.assertEqual(data['balance_dab_to_fayaa'], '5.005')
        self.assertEqual(data['unconfirmed_total'], '0')

    def test_reimbursements_both_directions_multiple_currencies_and_duplicate_protection(self):
        for name, amount, currency in [('Fayaa', '10.01', 'SAR'), ('Dab', '20.02', 'SAR'), ('Fayaa', '9', 'USD')]:
            self.store.add_expense(FAYAA, vendor='provider', invoice_id=name + currency, amount=amount,
                currency=currency, payer=name, payment_confirmed=True, paid_on='2026-10-16', evidence='receipt')
        self.assertEqual(self.store.expense_summary()['currencies']['SAR']['balance_dab_to_fayaa'], '-5.005')
        reimbursement = self.store.add_reimbursement(DAB, from_founder='Fayaa', to_founder='Dab', amount='8', currency='SAR', paid_on='2026-10-16', evidence='bank receipt', reference='transfer-1')
        self.assertEqual(self.store.expense_summary()['currencies']['SAR']['balance_dab_to_fayaa'], '2.995')
        self.store.add_reimbursement(FAYAA, from_founder='Dab', to_founder='Fayaa', amount='3', currency='SAR', paid_on='2026-10-16', evidence='receipt', reference='transfer-2')
        summary = Store(self.path).expense_summary()['currencies']
        self.assertEqual(summary['SAR']['balance_dab_to_fayaa'], '-0.005')
        self.assertEqual(summary['USD']['balance_dab_to_fayaa'], '4.5')
        self.assertEqual(Store(self.path).list_reimbursements()[0], reimbursement)
        args = dict(from_founder='Dab', to_founder='Fayaa', amount='1', currency='SAR', paid_on='2026-10-16', evidence='receipt', reference='transfer-1')
        with self.assertRaises(OpsError):
            self.store.add_reimbursement(FAYAA, **args)
        args['reference'] = 'different'
        for fields in ({'from_founder': 'Fayaa'}, {'evidence': ''}, {'paid_on': None}, {'currency': 'ZZZ'}, {'reference': ''}, {'amount': '0.0000001'}):
            bad = dict(args, **fields)
            with self.subTest(fields=fields), self.assertRaises(OpsError):
                self.store.add_reimbursement(FAYAA, **bad)

    def test_concurrent_writers_fence_task_edits_and_money_duplicates(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        task = self.store.create_task(FAYAA, 'shared')
        barrier = threading.Barrier(8)
        def change(index):
            other = Store(self.path)
            barrier.wait()
            try:
                other.update_task(DAB, task['id'], {'next_action': str(index)}, 1)
                return 'saved'
            except OpsError:
                return 'conflict'
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(change, range(8)))
        self.assertEqual(results.count('saved'), 1)
        self.assertEqual(results.count('conflict'), 7)
        barrier = threading.Barrier(8)
        def expense(_index):
            other = Store(self.path)
            barrier.wait()
            try:
                other.add_expense(FAYAA, vendor='shared', invoice_id='same', amount='0.01', currency='USD')
                return 'saved'
            except OpsError:
                return 'duplicate'
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(expense, range(8)))
        self.assertEqual(results.count('saved'), 1)
        self.assertEqual(len(Store(self.path).list_expenses()), 1)
        import sqlite3
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM audit').fetchone()[0], 3)

    def test_store_refuses_unrelated_database_and_symlink_without_modifying_them(self):
        import sqlite3
        other = os.path.join(self.tmp.name, 'other.sqlite3')
        with sqlite3.connect(other) as conn:
            conn.execute('CREATE TABLE unrelated (id INTEGER)')
        with self.assertRaises(OpsError):
            Store(other)
        with sqlite3.connect(other) as conn:
            self.assertEqual(conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [('unrelated',)])
        link = os.path.join(self.tmp.name, 'alias.sqlite3')
        os.symlink(self.path, link)
        with self.assertRaises(OpsError):
            Store(link)

    def test_lone_surrogates_are_rejected_centrally_before_persistence(self):
        task = self.store.create_task(FAYAA, 'العربية 😀')
        invoice = self.store.add_expense(FAYAA, vendor='Host', invoice_id='valid',
            amount='0.01', currency='SAR')
        before = self.store.read_state()
        for bad in ('\ud800', '\udfff'):
            operations = (
                lambda: self.store.create_task(FAYAA, bad),
                lambda: self.store.update_task(DAB, task['id'], {'evidence': bad}, 1),
                lambda: self.store.add_expense(FAYAA, vendor='Host', invoice_id=bad, amount='1', currency='SAR'),
                lambda: self.store.confirm_expense(DAB, invoice['id'], payer='Fayaa', paid_on='2026-10-16', evidence=bad),
                lambda: self.store.add_reimbursement(DAB, from_founder='Dab', to_founder='Fayaa',
                    amount='1', currency='SAR', paid_on='2026-10-16', evidence=bad, reference='bad-unicode'),
            )
            for index, operation in enumerate(operations):
                with self.subTest(surrogate=ascii(bad), operation=index):
                    with self.assertRaises(OpsError):
                        operation()
                    self.assertEqual(self.store.read_state(), before)
        with self.store._connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM audit').fetchone()[0], 2)

    def test_task_persists_with_provenance_and_private_permissions(self):
        task = self.store.create_task(FAYAA, 'مراجعة المصدر', plan_id='T02', plan_version='1')
        again = Store(self.path).get_task(task['id'])
        self.assertEqual(again, task)
        self.assertEqual(task['revision'], 1)
        self.assertEqual(task['created_by'], FAYAA)
        self.assertEqual(task['updated_by'], FAYAA)
        self.assertEqual(task['reviewer'], 'Fayaa + Dab')
        self.assertIsNone(task['due_date'])
        self.assertEqual(self.store.list_tasks(), [task])
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(os.path.dirname(self.path)).st_mode & 0o777, 0o700)
        with self.assertRaises(OpsError):
            self.store.create_task(1, 'not a founder')
