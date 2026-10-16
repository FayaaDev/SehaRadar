"""Dedicated SQLite project state shared by web and native operations handlers."""
import json
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal, localcontext
from pathlib import Path

FOUNDERS = {7123797904: 'Fayaa', 242367638: 'Dab'}
TASK_FIELDS = {'title', 'status', 'executor', 'reviewer', 'priority', 'due_date',
               'dependencies', 'blocker', 'waiting_on', 'next_action', 'evidence', 'plan_id', 'plan_version'}
STATUSES = ('todo', 'in_progress', 'blocked', 'review', 'done')
EXPENSE_FIELDS = {'vendor', 'invoice_id', 'amount', 'currency', 'payer', 'payment_confirmed',
                  'paid_on', 'evidence', 'service_period', 'category'}
CURRENCIES = frozenset('AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW UZS VED VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW ZWG'.split())


class OpsError(ValueError):
    """Safe validation/conflict error, suitable for founder-facing interfaces."""


def actor(actor_id):
    if type(actor_id) is not int or actor_id not in FOUNDERS:
        raise OpsError('Founder authentication required')
    return actor_id


def now():
    return datetime.now(timezone.utc).isoformat()


def text(value, name, limit=4000, required=False):
    if not isinstance(value, str) or len(value) > limit or '\x00' in value or (required and not value.strip()):
        raise OpsError(f'Invalid {name}')
    try:
        value.encode('utf-8')  # JSON escapes can decode to non-scalar surrogate code points.
    except UnicodeEncodeError:
        raise OpsError(f'Invalid {name}: Unicode scalar text required') from None
    return value


def date_value(value, name, required=False):
    if value is None and not required:
        return
    try:
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError()
    except (TypeError, ValueError):
        raise OpsError(f'Invalid {name}: use YYYY-MM-DD') from None


def decimal_string(value):
    result = format(value, 'f')
    return result.rstrip('0').rstrip('.') if '.' in result else result


def money(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,18}(?:\.[0-9]{1,6})?', value) or Decimal(value) <= 0:
        raise OpsError('Amount must be a positive exact decimal string (18 integer / 6 fractional digits maximum)')
    return format(Decimal(value), 'f')


class Store:
    def __init__(self, database_path):
        self.path = str(Path(database_path).absolute())
        parent = Path(self.path).parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if any(p.is_symlink() for p in (Path(self.path), *Path(self.path).parents)):
            raise OpsError('Database path must not traverse symlinks')
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        with self._connection(write=True) as conn:
            application_id = conn.execute('PRAGMA application_id').fetchone()[0]
            tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if application_id not in (0, 0x5348524F) or (application_id == 0 and tables):
                raise OpsError('Refusing unrelated database: use a dedicated project operations file')
            if application_id and conn.execute('PRAGMA user_version').fetchone()[0] != 1:
                raise OpsError('Unsupported operations schema version')
            os.chmod(parent, 0o700)
            os.chmod(self.path, 0o600)
            conn.execute('PRAGMA application_id=0x5348524F')
            conn.execute('PRAGMA user_version=1')
            for statement in (
                'CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, data TEXT NOT NULL)',
                'CREATE TABLE IF NOT EXISTS expenses (id TEXT PRIMARY KEY, data TEXT NOT NULL, dedupe TEXT NOT NULL UNIQUE)',
                'CREATE TABLE IF NOT EXISTS reimbursements (id TEXT PRIMARY KEY, data TEXT NOT NULL, dedupe TEXT NOT NULL UNIQUE)',
                'CREATE TABLE IF NOT EXISTS audit (sequence INTEGER PRIMARY KEY, kind TEXT NOT NULL, record_id TEXT NOT NULL, actor_id INTEGER NOT NULL, at TEXT NOT NULL, data TEXT NOT NULL)',
            ):
                conn.execute(statement)

    @contextmanager
    def _connection(self, write=False):
        conn = sqlite3.connect(self.path, timeout=15)
        try:
            conn.execute('PRAGMA foreign_keys=ON')
            if write:
                conn.execute('BEGIN IMMEDIATE')
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _save(self, conn, kind, record, actor_id, unique_key=None):
        payload = json.dumps(record, ensure_ascii=False)
        if unique_key is None:
            if kind == 'tasks':
                conn.execute('INSERT INTO tasks (id,data) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data', (record['id'], payload))
            else:
                conn.execute(f'UPDATE {kind} SET data=? WHERE id=?', (payload, record['id']))
        else:
            try:
                conn.execute(f'INSERT INTO {kind} (id,data,dedupe) VALUES (?,?,?)', (record['id'], payload, unique_key))
            except sqlite3.IntegrityError:
                raise OpsError('Duplicate invoice/reference already recorded') from None
        conn.execute('INSERT INTO audit(kind,record_id,actor_id,at,data) VALUES(?,?,?,?,?)',
                     (kind, record['id'], actor_id, now(), payload))

    def list_tasks(self, waiting_on=None):
        with self._connection() as conn:
            rows = [json.loads(r[0]) for r in conn.execute('SELECT data FROM tasks ORDER BY rowid')]
        return [r for r in rows if waiting_on is None or r['waiting_on'] == waiting_on]

    def get_task(self, task_id):
        with self._connection() as conn:
            row = conn.execute('SELECT data FROM tasks WHERE id=?', (task_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def create_task(self, actor_id, title, **fields):
        actor(actor_id)
        self._allowed(fields, TASK_FIELDS - {'title'})
        task = dict(id=uuid.uuid4().hex, title=title, status='todo', executor='',
                    reviewer='Fayaa + Dab', priority='normal', due_date=None, dependencies=[],
                    blocker='', waiting_on='', next_action='', evidence='', plan_id='', plan_version='',
                    revision=1, created_by=actor_id, updated_by=actor_id, created_at=now(), updated_at=now())
        task.update(fields)
        with self._connection(write=True) as conn:
            self._validate_task(conn, task)
            self._save(conn, 'tasks', task, actor_id)
        return task

    def list_expenses(self):
        with self._connection() as conn:
            return [json.loads(r[0]) for r in conn.execute('SELECT data FROM expenses ORDER BY rowid')]

    def _validate_expense(self, record):
        for key in ('vendor', 'invoice_id', 'evidence', 'service_period', 'category'):
            text(record[key], key, 4000 if key == 'evidence' else 240, key in ('vendor', 'invoice_id'))
        record['amount'] = money(record['amount'])
        if not isinstance(record['currency'], str) or record['currency'] not in CURRENCIES:
            raise OpsError('Invalid ISO currency')
        if type(record['payment_confirmed']) is not bool:
            raise OpsError('payment_confirmed must be boolean')
        if record['payer'] not in ('Fayaa', 'Dab', None):
            raise OpsError('Invalid payer')
        date_value(record['paid_on'], 'paid_on')
        if record['payment_confirmed']:
            if not record['payer'] or not record['paid_on'] or not record['evidence'].strip():
                raise OpsError('Payment confirmation requires payer, paid_on and evidence')
        elif record['paid_on'] is not None:
            raise OpsError('Unconfirmed invoice cannot have a payment date')

    def add_expense(self, actor_id, **fields):
        actor(actor_id)
        self._allowed(fields, EXPENSE_FIELDS)
        record = dict(id=uuid.uuid4().hex, vendor='', invoice_id='', amount='', currency='',
                      payer=None, payment_confirmed=False, paid_on=None, evidence='',
                      service_period='', category='', revision=1, created_by=actor_id,
                      updated_by=actor_id, created_at=now(), updated_at=now(), confirmed_by=None)
        record.update(fields)
        self._validate_expense(record)
        if record['payment_confirmed']:
            record['confirmed_by'] = actor_id
        key = json.dumps([record['vendor'].strip().casefold(), record['invoice_id'].strip().casefold()])
        with self._connection(write=True) as conn:
            self._save(conn, 'expenses', record, actor_id, key)
        return record

    @staticmethod
    def validate_expense_confirmation(fields):
        Store._allowed(fields, {'payer', 'paid_on', 'evidence', 'payment_confirmed'})
        if fields.get('payment_confirmed', True) is not True:
            raise OpsError('Explicit payment confirmation required')
        if not {'payer', 'paid_on', 'evidence'} <= fields.keys():
            raise OpsError('Payment confirmation requires explicit payer, paid_on and evidence')
        text(fields['evidence'], 'evidence', required=True)
        date_value(fields['paid_on'], 'paid_on', required=True)
        if fields['payer'] not in ('Fayaa', 'Dab'):
            raise OpsError('Invalid payer')

    def confirm_expense(self, actor_id, expense_id, **fields):
        actor(actor_id)
        self.validate_expense_confirmation(fields)
        with self._connection(write=True) as conn:
            row = conn.execute('SELECT data FROM expenses WHERE id=?', (expense_id,)).fetchone()
            if row is None:
                raise OpsError('Expense not found')
            record = json.loads(row[0])
            if record['payment_confirmed']:
                raise OpsError('Payment already confirmed; cannot overwrite')
            record.update(fields)
            record['payment_confirmed'] = True
            self._validate_expense(record)
            record.update(confirmed_by=actor_id, updated_by=actor_id, updated_at=now(), revision=record['revision'] + 1)
            self._save(conn, 'expenses', record, actor_id)
        return record

    def list_reimbursements(self):
        with self._connection() as conn:
            return [json.loads(r[0]) for r in conn.execute('SELECT data FROM reimbursements ORDER BY rowid')]

    @staticmethod
    def validate_reimbursement(fields):
        allowed = {'from_founder', 'to_founder', 'amount', 'currency', 'paid_on', 'evidence', 'reference'}
        Store._allowed(fields, allowed)
        if set(fields) != allowed:
            raise OpsError('All reimbursement fields required')
        record = dict(fields)
        if record['from_founder'] not in ('Fayaa', 'Dab') or record['to_founder'] not in ('Fayaa', 'Dab') or record['from_founder'] == record['to_founder']:
            raise OpsError('Reimbursement must be between different founders')
        record['amount'] = money(record['amount'])
        if not isinstance(record['currency'], str) or record['currency'] not in CURRENCIES:
            raise OpsError('Invalid ISO currency')
        date_value(record['paid_on'], 'paid_on', required=True)
        text(record['evidence'], 'evidence', required=True)
        text(record['reference'], 'reference', limit=240, required=True)
        return record

    def add_reimbursement(self, actor_id, **fields):
        actor(actor_id)
        record = self.validate_reimbursement(fields)
        record.update(id=uuid.uuid4().hex, created_by=actor_id, created_at=now())
        with self._connection(write=True) as conn:
            self._save(conn, 'reimbursements', record, actor_id, record['reference'].strip().casefold())
        return record

    def read_state(self):
        """Tasks and ledger rows from one read-only snapshot, with supporting totals."""
        with self._connection() as conn:
            conn.execute('BEGIN')
            state = {table: [json.loads(row[0]) for row in conn.execute(
                f'SELECT data FROM {table} ORDER BY rowid')]
                for table in ('tasks', 'expenses', 'reimbursements')}
        state['summary'] = self._expense_summary(state['expenses'], state['reimbursements'])
        return state

    def expense_summary(self):
        # One read snapshot; no FX or assumptions about unrecorded invoices.
        with self._connection() as conn:
            conn.execute('BEGIN')
            expenses = [json.loads(row[0]) for row in conn.execute('SELECT data FROM expenses')]
            reimbursements = [json.loads(row[0]) for row in conn.execute('SELECT data FROM reimbursements')]
        return self._expense_summary(expenses, reimbursements)

    @staticmethod
    def _expense_summary(expenses, reimbursements):
        with localcontext() as ctx:
            ctx.prec = 80
            currencies = {}
            for item in expenses:
                current = currencies.setdefault(item['currency'], dict(confirmed_total=Decimal(0),
                    unconfirmed_total=Decimal(0), paid_by={'Fayaa': Decimal(0), 'Dab': Decimal(0)}))
                amount = Decimal(item['amount'])
                if item['payment_confirmed']:
                    current['confirmed_total'] += amount
                    current['paid_by'][item['payer']] += amount
                else:
                    current['unconfirmed_total'] += amount
            transfers = {}
            for item in reimbursements:
                currencies.setdefault(item['currency'], dict(confirmed_total=Decimal(0),
                    unconfirmed_total=Decimal(0), paid_by={'Fayaa': Decimal(0), 'Dab': Decimal(0)}))
                transfers[item['currency']] = transfers.get(item['currency'], Decimal(0)) + Decimal(item['amount']) * (1 if item['from_founder'] == 'Fayaa' else -1)
            for currency, current in currencies.items():
                current['balance_dab_to_fayaa'] = (current['paid_by']['Fayaa'] - current['paid_by']['Dab']) / 2
                current['balance_dab_to_fayaa'] += transfers.get(currency, Decimal(0))
                current['paid_by'] = {k: decimal_string(v) for k, v in current['paid_by'].items()}
                for key in ('confirmed_total', 'unconfirmed_total', 'balance_dab_to_fayaa'):
                    current[key] = decimal_string(current[key])
        return dict(currencies=currencies, recorded_only=True,
                    coverage='Recorded-only ledger; incomplete coverage of actual project spending. No FX or payment execution.')

    @staticmethod
    def _allowed(fields, allowed):
        if not isinstance(fields, dict) or set(fields) - allowed:
            raise OpsError('Unknown or immutable fields')

    def _validate_task(self, conn, task):
        for key in TASK_FIELDS - {'dependencies', 'due_date'}:
            text(task[key], key, 240 if key == 'title' else 4000, key == 'title')
        if task['status'] not in STATUSES:
            raise OpsError('Invalid status')
        date_value(task['due_date'], 'due_date')
        deps = task['dependencies']
        if not isinstance(deps, list) or len(deps) > 100 or any(not isinstance(d, str) for d in deps) or len(set(deps)) != len(deps):
            raise OpsError('Invalid dependencies')
        graph = {r['id']: r['dependencies'] for r in (json.loads(row[0]) for row in conn.execute('SELECT data FROM tasks'))}
        if any(d not in graph or d == task['id'] for d in deps):
            raise OpsError('Unknown or self dependency')
        graph[task['id']] = deps
        visiting, visited = set(), set()

        def visit(node):
            if node in visiting:
                raise OpsError('Dependency cycle')
            if node not in visited:
                visiting.add(node)
                for dep in graph[node]:
                    visit(dep)
                visiting.remove(node)
                visited.add(node)
        for node in graph:
            visit(node)
        if task['status'] == 'done' and not task['evidence'].strip():
            raise OpsError('Completion requires evidence')

    def update_task(self, actor_id, task_id, changes, expected_revision):
        actor(actor_id)
        self._allowed(changes, TASK_FIELDS)
        if type(expected_revision) is not int or expected_revision < 1:
            raise OpsError('Invalid expected_revision')
        with self._connection(write=True) as conn:
            row = conn.execute('SELECT data FROM tasks WHERE id=?', (task_id,)).fetchone()
            if row is None:
                raise OpsError('Task not found')
            task = json.loads(row[0])
            if task['revision'] != expected_revision:
                raise OpsError('Revision conflict: reload before editing')
            task.update(changes)
            self._validate_task(conn, task)
            task.update(revision=expected_revision + 1, updated_by=actor_id, updated_at=now())
            self._save(conn, 'tasks', task, actor_id)
        return task
