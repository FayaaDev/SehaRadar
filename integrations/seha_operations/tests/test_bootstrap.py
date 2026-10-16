"""Explicit legacy-import fixtures, not evidence of an actual payment."""
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from seha_ops.store import Store, OpsError

path=Path(__file__).resolve().parents[1]/'seha_ops'/'bootstrap.py'
if path.exists():
    spec=importlib.util.spec_from_file_location('bootstrap_under_test',path)
    assert spec is not None and spec.loader is not None
    bootstrap=importlib.util.module_from_spec(spec); spec.loader.exec_module(bootstrap)
else:
    bootstrap=SimpleNamespace()

class ImportTests(unittest.TestCase):
    def ledger(self):
        return {'schema_version':1,'project':'SehaRadar','entries':[{
            'vendor':'Fixture vendor','invoice_id':'fixture-1','invoice_amount':'10.46',
            'currency':'USD','payment_status':'unconfirmed','evidence_image':'fixture: invoice notification',
            'category':'fixture annual expense','service_period':None}]}
    def test_legacy_invoice_import_is_idempotent_and_never_asserts_payment(self):
        self.assertTrue(callable(getattr(bootstrap,'import_legacy_invoices',None)), 'legacy invoice importer missing')
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'ops'/'operations.sqlite3')
            first=bootstrap.import_legacy_invoices(store,self.ledger(),7123797904)
            second=bootstrap.import_legacy_invoices(store,self.ledger(),7123797904)
            self.assertEqual(len(first['imported']),1)
            self.assertEqual(len(second['existing']),1)
            records=store.list_expenses()
            self.assertEqual(len(records),1)
            self.assertFalse(records[0]['payment_confirmed'])
            summary=store.expense_summary()['currencies']['USD']
            self.assertEqual(summary['confirmed_total'],'0')
            self.assertEqual(summary['unconfirmed_total'],'10.46')
            self.assertEqual(summary['balance_dab_to_fayaa'],'0')

    def test_invalid_later_invoice_is_rejected_before_any_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'ops'/'operations.sqlite3')
            ledger=self.ledger()
            row=dict(ledger['entries'][0],invoice_id='fixture-2',invoice_amount='not-money')
            ledger['entries'].append(row)
            with self.assertRaises(OpsError): bootstrap.import_legacy_invoices(store,ledger,7123797904)
            self.assertEqual(store.list_expenses(),[])

    def test_conflicting_existing_invoice_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'ops'/'operations.sqlite3')
            existing=store.add_expense(7123797904,vendor='Fixture vendor',invoice_id='fixture-1',amount='11.00',currency='USD')
            before=store.list_expenses()
            with self.assertRaises(OpsError): bootstrap.import_legacy_invoices(store,self.ledger(),7123797904)
            self.assertEqual(store.list_expenses(),before)

    def test_duplicate_input_identity_is_rejected_before_any_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'ops'/'operations.sqlite3')
            ledger=self.ledger(); ledger['entries'].append(dict(ledger['entries'][0],vendor=' FIXTURE VENDOR '))
            with self.assertRaises(OpsError): bootstrap.import_legacy_invoices(store,ledger,7123797904)
            self.assertEqual(store.list_expenses(),[])

    def test_reimport_does_not_downgrade_later_proven_payment(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'ops'/'operations.sqlite3')
            first=bootstrap.import_legacy_invoices(store,self.ledger(),7123797904)
            store.confirm_expense(7123797904,first['imported'][0],payer='Fayaa',paid_on='2026-10-16',evidence='fixture payment receipt')
            before=store.list_expenses()
            bootstrap.import_legacy_invoices(store,self.ledger(),7123797904)
            self.assertEqual(store.list_expenses(),before)
            self.assertTrue(before[0]['payment_confirmed'])

    def test_concurrent_duplicate_import_remains_reconcilable_without_duplicate_money(self):
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'ops'/'operations.sqlite3'; Store(path)
            def run(_):
                try: return bootstrap.import_legacy_invoices(Store(path),self.ledger(),7123797904)
                except OpsError as exc:
                    self.assertIn('Duplicate invoice/reference',str(exc))
                    return None
            with ThreadPoolExecutor(max_workers=6) as pool: list(pool.map(run,range(12)))
            store=Store(path)
            self.assertEqual(len(store.list_expenses()),1)
            self.assertEqual(store.expense_summary()['currencies']['USD']['unconfirmed_total'],'10.46')
            self.assertEqual(len(bootstrap.import_legacy_invoices(store,self.ledger(),7123797904)['existing']),1)

if __name__=='__main__': unittest.main()
