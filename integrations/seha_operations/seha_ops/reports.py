"""Read-only task/accounting brief; no model calls or editorial mutations."""
from datetime import date, datetime
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import re
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

RIYADH = ZoneInfo('Asia/Riyadh')
CHAT_ID = -5042654924
BOT_ID = 8739073650


def render_report(store, now=None, approval_reader=None):
    now = now or datetime.now(RIYADH)
    if now.tzinfo is None:
        raise ValueError('timezone-aware report time required')
    today = now.astimezone(RIYADH).date()
    tasks = store.list_tasks()
    lines = [f'تقرير SehaRadar — {today.isoformat()} (Asia/Riyadh)',
             'المصدر: سجل التشغيل الفعلي؛ لا يعني اكتمال جميع أعمال المشروع.']
    for task in tasks:
        status = task['status']
        due = task.get('due_date')
        overdue = bool(due and date.fromisoformat(due) < today and status != 'done')
        due_today = due == today.isoformat() and status != 'done'
        flags = (' — متأخر' if overdue else '') + (' — مستحق اليوم' if due_today else '')
        lines.append(f"\n{task['id']} — {task['title']} [{status}]{flags}")
        lines.append(f"المنفذ: {task.get('executor') or 'غير محدد'}؛ المراجع: {task.get('reviewer') or 'غير محدد'}؛ الموعد: {due or 'غير محدد'}")
        if task.get('dependencies'):
            lines.append('الاعتماديات: ' + ', '.join(task['dependencies']))
        if task.get('blocker'):
            lines.append('العائق: ' + task['blocker'])
        if task.get('waiting_on'):
            lines.append('عند: ' + task['waiting_on'])
        if task.get('next_action'):
            lines.append('الخطوة التالية: ' + task['next_action'])
        if task.get('evidence'):
            lines.append('دليل مسجل: ' + task['evidence'])
        elif status == 'done':
            lines.append('تنبيه: لا دليل مسجل؛ لا يعد إنجازًا متحققًا.')
    if not tasks:
        lines.append('لا مهام مسجلة؛ هذا لا يثبت عدم وجود أعمال خارج السجل.')
    lines.append('\nالموافقات:')
    if approval_reader is None:
        lines.append('غير متاح — لم يُربط سجل الموافقات؛ لا يُفترض اكتمالها.')
    else:
        try:
            approval_lines = approval_reader()
            if not isinstance(approval_lines, list) or not all(isinstance(x, str) for x in approval_lines):
                raise ValueError('invalid approval reader')
            lines.extend(approval_lines or ['لا خطط مسجلة؛ لا تفويض جديد من هذا التقرير.'])
        except Exception:
            lines.append('غير متاح — تعذر قراءة سجل الموافقات؛ لا يُفترض اكتمالها.')
    money = store.expense_summary()
    lines.append('\nالمصاريف والتسويات — السجل فقط، وليس حصرًا كاملًا لتكاليف التشغيل:')
    if not money['currencies']:
        lines.append('لا مصاريف مسجلة؛ التكلفة الفعلية الإجمالية غير متاحة.')
    for currency, summary in sorted(money['currencies'].items()):
        lines.append(f"{currency}: مدفوع مؤكد {summary['confirmed_total']}؛ فواتير غير مؤكدة الدفع {summary['unconfirmed_total']}")
        lines.append(f"مدفوعات Fayaa {summary['paid_by']['Fayaa']}؛ مدفوعات Dab {summary['paid_by']['Dab']}؛ صافي Dab إلى Fayaa {summary['balance_dab_to_fayaa']} (السالب بالعكس)")
    return '\n'.join(lines)


def chunk_report(text, limit=3800):
    if not isinstance(text, str) or not text or type(limit) is not int or not 2 <= limit <= 3800:
        raise ValueError('invalid report text')
    parts, buffer, size = [], [], 0
    for char in text:
        if 0xD800 <= ord(char) <= 0xDFFF:
            raise ValueError('invalid report unicode')
        width = 2 if ord(char) > 0xFFFF else 1
        if size + width > limit:
            parts.append(''.join(buffer))
            buffer, size = [], 0
        buffer.append(char)
        size += width
    if buffer:
        parts.append(''.join(buffer))
    return parts


class DeliveryJournal:
    """At-most-once report batches: an interrupted send is NEVER retried blindly."""
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.fchmod(fd, 0o600)
        os.close(fd)
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS report_batches '
                       '(day TEXT PRIMARY KEY,state TEXT NOT NULL,text TEXT NOT NULL,receipts TEXT NOT NULL)')

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, day):
        with self._db() as db:
            row = db.execute('SELECT * FROM report_batches WHERE day=?', (day,)).fetchone()
        if row is None:
            return None
        return {'day':row['day'], 'state':row['state'], 'receipts':json.loads(row['receipts'])}

    def send(self, day, text, sender):
        if date.fromisoformat(day).isoformat() != day or not isinstance(text, str) or not text:
            raise ValueError('invalid report batch')
        with self._db() as db:
            claimed = db.execute('INSERT OR IGNORE INTO report_batches VALUES (?,\'sending\',?,\'[]\')',
                                 (day,text)).rowcount == 1
        if not claimed:
            return self.get(day)
        receipts = []
        try:
            for part in chunk_report(text):
                receipt = sender(part)
                if (not isinstance(receipt, dict) or receipt.get('chat_id') != CHAT_ID
                        or receipt.get('bot_id') != BOT_ID or type(receipt.get('message_id')) is not int
                        or receipt['message_id'] <= 0 or receipt.get('text') != part):
                    raise ValueError('unverified report receipt')
                receipts.append({key:receipt[key] for key in ('chat_id','bot_id','message_id')})
                with self._db() as db:
                    db.execute('UPDATE report_batches SET receipts=? WHERE day=?',
                               (json.dumps(receipts),day))
        except Exception:
            with self._db() as db:
                db.execute('UPDATE report_batches SET state=\'uncertain\' WHERE day=?', (day,))
            return self.get(day)
        with self._db() as db:
            db.execute('UPDATE report_batches SET state=\'sent\',receipts=? WHERE day=?',
                       (json.dumps(receipts),day))
        return self.get(day)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class TelegramSender:
    def __init__(self, token, *, opener=None):
        if not isinstance(token, str) or not re.fullmatch(str(BOT_ID)+r':[A-Za-z0-9_-]{20,}', token):
            raise ValueError('expected seha-bot credential unavailable')
        self._token = token
        self._opener = opener or build_opener(NoRedirect())

    def __call__(self, text):
        payload = {'chat_id':CHAT_ID, 'text':text, 'disable_web_page_preview':True}
        request = Request('https://api.telegram.org/bot'+self._token+'/sendMessage',
                          data=json.dumps(payload,ensure_ascii=False).encode(), method='POST',
                          headers={'Content-Type':'application/json'})
        try:
            with self._opener.open(request, timeout=15) as response:
                raw = response.read(1048577)
                if response.status != 200 or len(raw) > 1048576:
                    raise ValueError('invalid report receipt')
                body = json.loads(raw)
            if not isinstance(body, dict) or body.get('ok') is not True:
                raise ValueError('unconfirmed report')
            result = body['result']
            if result['from'].get('is_bot') is not True:
                raise ValueError('invalid bot receipt')
            return {'chat_id':result['chat']['id'], 'bot_id':result['from']['id'],
                    'message_id':result['message_id'], 'text':result['text']}
        except Exception:
            raise ValueError('report transport unconfirmed; inspect durable journal') from None


def load_scoped_token(home):
    from hermes_constants import get_hermes_home
    from agent.secret_scope import current_secret_scope, current_secret_scope_home, get_secret, load_env_file
    home = Path(home).resolve()
    if home.name != 'seha-bot' or Path(get_hermes_home()).resolve() != home:
        raise ValueError('exact seha-bot profile required')
    scope = current_secret_scope()
    if scope is not None:
        scope_home = current_secret_scope_home()
        if not scope_home or Path(scope_home).resolve() != home or not scope.get('TELEGRAM_BOT_TOKEN'):
            raise ValueError('exact active-profile Telegram credential unavailable')
        token = get_secret('TELEGRAM_BOT_TOKEN')
    else:
        # Do not union os.environ or the default profile into this lookup.
        values = load_env_file(home / '.env')
        token = values.get('TELEGRAM_BOT_TOKEN','')
    if not isinstance(token, str) or not re.fullmatch(str(BOT_ID)+r':[A-Za-z0-9_-]{20,}',token):
        raise ValueError('expected seha-bot credential unavailable')
    return token


def read_approval_lines(path, *, now=None):
    now = now or datetime.now(RIYADH)
    if now.tzinfo is None:
        raise ValueError('timezone-aware approval time required')
    uri = Path(path).resolve(strict=True).as_uri() + '?mode=ro'
    lines = ['تصويت محفوظ من النظام الأصلي؛ ليس تفويض تنفيذ أو دمج أو نشر.']
    with sqlite3.connect(uri, uri=True) as db:
        db.row_factory = sqlite3.Row
        plans = db.execute('SELECT p.plan_id,p.version,p.expires_at FROM plans p WHERE p.version='
                           '(SELECT MAX(q.version) FROM plans q WHERE q.plan_id=p.plan_id) ORDER BY p.plan_id').fetchall()
        for plan in plans:
            votes = {row['founder_id']:row['action'] for row in db.execute(
                'SELECT founder_id,action FROM votes WHERE plan_id=? AND version=?',
                (plan['plan_id'],plan['version']))}
            missing = [name for uid,name,action in ((7123797904,'Fayaa','approve_ahmad'),
                        (242367638,'Dab','approve_abdullah')) if votes.get(uid) != action]
            labels = {'approve_ahmad':'موافق', 'approve_abdullah':'موافق',
                      'change':'طلب تعديل', 'reject':'رفض', 'pending':'بانتظار'}
            decisions = ', '.join(name+': '+labels.get(votes.get(uid,'pending'),'حالة غير معروفة') for uid,name in
                                  ((7123797904,'Fayaa'),(242367638,'Dab')))
            expiry = ' — منتهية الصلاحية، لا بدء' if plan['expires_at'] <= now.timestamp() else ''
            lines.append(f"{plan['plan_id']} v{plan['version']}{expiry}: {decisions}; بانتظار: "
                         + (', '.join(missing) or 'لا أحد حسب التصويت المحفوظ فقط'))
    return lines


def run_scheduled(store, journal, sender, *, now=None, approval_reader=None):
    now = now or datetime.now(RIYADH)
    if now.tzinfo is None:
        raise ValueError('timezone-aware schedule time required')
    local = now.astimezone(RIYADH)
    if (local.hour, local.minute) != (10, 0):
        return {'state':'not_due'}
    text = render_report(store, now=local, approval_reader=approval_reader)
    return journal.send(local.date().isoformat(), text, sender)


def main(argv=None):
    import argparse
    import sys
    parser = argparse.ArgumentParser(description='SehaRadar project-only daily report')
    parser.add_argument('--send-scheduled', action='store_true')
    args = parser.parse_args(argv)
    if args.send_scheduled and os.environ.get('SEHA_OPS_REPORTS_ENABLED') != '1':
        return 0
    now = datetime.now(RIYADH)
    if args.send_scheduled and (now.hour,now.minute) != (10,0):
        return 0
    try:
        from hermes_constants import get_hermes_home
        from seha_ops.store import Store
        home = Path(get_hermes_home()).resolve()
        if home.name != 'seha-bot':
            raise ValueError('exact seha-bot profile required')
        directory = home / 'state' / 'seha-operations'
        database = directory / 'operations.sqlite3'
        if not database.is_file():
            raise ValueError('operations store has not been initialized')
        store = Store(database)
        reader = lambda:read_approval_lines(home / 'state' / 'approvals' / 'approvals.sqlite3',now=now)
        if not args.send_scheduled:
            print(render_report(store,now=now,approval_reader=reader))
            return 0
        journal = DeliveryJournal(directory / 'reports.sqlite3')
        result = run_scheduled(store,journal,TelegramSender(load_scoped_token(home)),now=now,approval_reader=reader)
        if not result or result.get('state') not in ('sent','not_due'):
            print('SehaRadar report held; inspect the dedicated delivery journal. No automatic resend.',file=sys.stderr)
            return 2
        # The script sends directly and returns no stdout: cron cannot deliver a duplicate.
        return 0
    except Exception:
        print('SehaRadar report unavailable; no automatic resend. Inspect scoped state/configuration.',file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
