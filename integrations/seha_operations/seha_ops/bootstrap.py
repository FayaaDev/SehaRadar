"""Explicit migration of unpaid invoice notifications; no payment inference or legacy writes."""
from decimal import Decimal
from seha_ops.store import CURRENCIES, OpsError, actor, money, text


def import_legacy_invoices(store, ledger, actor_id):
    actor(actor_id)
    if (not isinstance(ledger, dict) or type(ledger.get('schema_version')) is not int
            or ledger['schema_version'] != 1 or ledger.get('project') != 'SehaRadar'
            or not isinstance(ledger.get('entries'), list)):
        raise OpsError('Unsupported legacy invoice ledger')
    pending, identities = [], set()
    existing = {(row['vendor'].strip().casefold(),row['invoice_id'].strip().casefold()):row
                for row in store.list_expenses()}
    outcome = {'imported':[], 'existing':[]}
    for row in ledger['entries']:
        if not isinstance(row, dict) or row.get('payment_status') != 'unconfirmed':
            raise OpsError('Legacy payment claims require separate evidence review')
        fields = {'vendor':row.get('vendor'), 'invoice_id':row.get('invoice_id'),
                  'amount':money(row.get('invoice_amount')), 'currency':row.get('currency'),
                  'payer':None, 'payment_confirmed':False, 'paid_on':None,
                  'evidence':row.get('evidence_image',''),
                  'category':row.get('category') if row.get('category') is not None else '',
                  'service_period':row.get('service_period') if row.get('service_period') is not None else ''}
        for key in ('vendor','invoice_id','evidence','category','service_period'):
            text(fields[key],key,4000 if key=='evidence' else 240,key in ('vendor','invoice_id','evidence'))
        if not isinstance(fields['currency'],str) or fields['currency'] not in CURRENCIES:
            raise OpsError('Invalid ISO currency')
        identity = (fields['vendor'].strip().casefold(),fields['invoice_id'].strip().casefold())
        if identity in identities:
            raise OpsError('Duplicate invoice identity within legacy input')
        identities.add(identity)
        item = existing.get(identity)
        if item is not None:
            if Decimal(item['amount']) != Decimal(fields['amount']) or item['currency'] != fields['currency']:
                raise OpsError('Existing invoice differs; reconcile without overwriting')
            outcome['existing'].append(item['id'])
        else:
            pending.append(fields)
    # Store provides atomic audited single-invoice writes and durable identity uniqueness.
    # Concurrent mutations/conflicts fail closed; rerun only to reconcile preserved identities.
    for fields in pending:
        outcome['imported'].append(store.add_expense(actor_id,**fields)['id'])
    return outcome
