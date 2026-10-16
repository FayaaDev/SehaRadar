"""Native operations controls; one canonical Store, no polling consumer."""
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from .store import Store

CHAT_ID = -5042654924
FOUNDERS = {7123797904: 'Fayaa', 242367638: 'Dab'}

MONEY_HOLD_MESSAGE = ('واقعة الدفع معلّقة بسبب نتيجة غير مؤكدة. راجع /expenses واطلب مراجعة سجل الدفع '
                      'والطلب السابق من المؤسسين قبل أي إعادة إرسال؛ لا يُرفع التعليق تلقائيًا.')


class MoneyEventHeld(ValueError):
    """An earlier claimed intent requires separately reviewed reconciliation."""


class Operations:
    def __init__(self, store, button, markup, database=None, clock=time.time, report_renderer=None, route_resolver=None):
        self.store = store
        self.button, self.markup = button, markup
        self.clock = clock
        self.report_renderer = report_renderer
        self.route_resolver = route_resolver or (lambda name: None)
        if database is None:
            database = getattr(store, 'path', None) or store.database
        self.database = Path(database)
        self.database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.database, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        with self.db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS ops_telegram_proposals (
                nonce TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL,
                snapshot TEXT NOT NULL, actor INTEGER NOT NULL, chat INTEGER NOT NULL,
                message INTEGER NOT NULL, bot INTEGER NOT NULL, expires REAL NOT NULL,
                state TEXT NOT NULL, callback_id TEXT UNIQUE,
                UNIQUE(chat,message,bot))''')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def frozen(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)

    def expense_snapshot(self, expense_id):
        item = next((r for r in self.store.list_expenses() if r['id'] == expense_id), None)
        if item is None or item.get('payment_confirmed') is True:
            raise ValueError('unavailable invoice')
        return self.frozen(item)

    @staticmethod
    def event_key(kind, payload):
        return payload['reference'].strip().casefold() if kind == 'reimburse' else payload['expense_id']

    def require_unheld_event(self, db, kind, payload):
        # Inspect all durable claims, not just the latest card or this actor/nonce.
        previous = db.execute("SELECT payload FROM ops_telegram_proposals WHERE kind=? AND state IN ('processing','uncertain')",
                              (kind,)).fetchall()
        key = self.event_key(kind, payload)
        if any(self.event_key(kind, json.loads(prior['payload'])) == key for prior in previous):
            raise MoneyEventHeld(MONEY_HOLD_MESSAGE)

    @staticmethod
    def validate_money_payload(kind, payload):
        if kind not in ('confirmexpense', 'reimburse'):
            raise ValueError('unknown proposal kind')
        required = ({'expense_id','payer','paid_on','evidence'} if kind == 'confirmexpense' else
                    {'from_founder','to_founder','amount','currency','paid_on','evidence','reference'})
        if not isinstance(payload, dict) or set(payload) != required:
            raise ValueError('invalid confirmation')
        if kind == 'confirmexpense':
            Store.validate_expense_confirmation({key:value for key, value in payload.items() if key != 'expense_id'})
        else:
            Store.validate_reimbursement(payload)

    async def propose(self, message, actor, context, payload, kind='confirmexpense'):
        self.validate_money_payload(kind, payload)
        snapshot = self.expense_snapshot(payload['expense_id']) if kind == 'confirmexpense' else ''
        text = ('تأكيد دفع — لا يتم تحويل أي مال. التأكيد يسجّل واقعة الدفع فقط.\n'
                + kind + '\n' + self.frozen(payload) + '\nالفاتورة:\n' + snapshot)
        if len(text.encode('utf-16-le')) // 2 > 3800:
            raise ValueError('proposal too large')
        sent = await self.tell(message, text)
        sender = getattr(sent, 'from_user', None)
        if not (sent and type(sent.message_id) is int and sent.message_id > 0
                and sent.chat.id == CHAT_ID and sender and sender.id == context.bot.id
                and sender.is_bot is True and sent.text == text):
            raise ValueError('unverified receipt')
        nonce = secrets.token_hex(12)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            self.require_unheld_event(db, kind, payload)
            previous = db.execute("SELECT nonce,payload FROM ops_telegram_proposals WHERE kind=? AND state='pending'", (kind,)).fetchall()
            for prior in previous:
                if self.event_key(kind, json.loads(prior['payload'])) == self.event_key(kind, payload):
                    db.execute("UPDATE ops_telegram_proposals SET state='superseded' WHERE nonce=?", (prior['nonce'],))
            db.execute('INSERT INTO ops_telegram_proposals VALUES (?,?,?,?,?,?,?,?,?,?,NULL)',
                       (nonce, kind, self.frozen(payload), snapshot, actor, CHAT_ID,
                        sent.message_id, context.bot.id, self.clock()+600, 'pending'))
        buttons = [self.button(label, callback_data=f'seha_money:{nonce}:{action}')
                   for label, action in (('تأكيد','confirm'), ('إلغاء','cancel'))]
        await sent.edit_reply_markup(reply_markup=self.markup([buttons]))

    async def money_callback(self, query, context):
        match = re.fullmatch(r'seha_money:([a-f0-9]{24}):(confirm|cancel)', query.data or '')
        sender = getattr(query.message, 'from_user', None)
        if not (match and sender and sender.is_bot is True and sender.id == context.bot.id
                and isinstance(query.id, str) and 1 <= len(query.id) <= 128):
            return
        nonce, action = match.groups()
        # A committed processing intent is a fail-closed barrier. Never retry uncertain writes.
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM ops_telegram_proposals WHERE nonce=? AND actor=? AND chat=? AND message=? AND bot=?',
                             (nonce, query.from_user.id, CHAT_ID, query.message.message_id, context.bot.id)).fetchone()
            if not row or row['state'] != 'pending' or self.clock() >= row['expires']:
                return
            payload = json.loads(row['payload'])
            if action == 'confirm':
                self.validate_money_payload(row['kind'], payload)
                self.require_unheld_event(db, row['kind'], payload)
            if row['kind'] == 'confirmexpense' and row['snapshot'] != self.expense_snapshot(payload['expense_id']):
                raise ValueError('stale invoice')
            db.execute('UPDATE ops_telegram_proposals SET state=?,callback_id=? WHERE nonce=?',
                       ('cancelled' if action == 'cancel' else 'processing', query.id, nonce))
        if action == 'cancel':
            await self.tell(query.message, 'أُلغي الطلب؛ لم تُسجّل دفعة.')
            return
        try:
            if row['kind'] == 'confirmexpense':
                expense_id = payload.pop('expense_id')
                self.store.confirm_expense(query.from_user.id, expense_id, **payload)
            elif row['kind'] == 'reimburse':
                self.store.add_reimbursement(query.from_user.id, **payload)
            else:
                raise ValueError('unknown proposal kind')
        except Exception:
            with self.db() as db:
                db.execute("UPDATE ops_telegram_proposals SET state='uncertain' WHERE nonce=?", (nonce,))
            raise
        with self.db() as db:
            db.execute("UPDATE ops_telegram_proposals SET state='done' WHERE nonce=?", (nonce,))
        await self.tell(query.message, 'حُفظ تأكيد الدفع. راجع /expenses؛ لا يتم تحويل أي مال.')

    @staticmethod
    def allowed(update, founder=True):
        query = getattr(update, 'callback_query', None)
        message = getattr(query, 'message', None) if query else getattr(update, 'effective_message', None)
        actor = getattr(query, 'from_user', None) if query else getattr(update, 'effective_user', None)
        return bool(message and getattr(getattr(message, 'chat', None), 'id', None) == CHAT_ID
                    and getattr(message, 'sender_chat', None) is None and actor
                    and type(getattr(actor, 'id', None)) is int and actor.id > 0
                    and getattr(actor, 'is_bot', None) is False
                    and actor.id not in (1087968824, 777000)
                    and (not founder or actor.id in FOUNDERS))

    async def tell(self, message, text, **kwargs):
        # Empty mode explicitly disables global HTML/Markdown defaults and never serializes null.
        chunks, current, units = [], [], 0
        for char in text:
            size = len(char.encode('utf-16-le')) // 2
            if units + size > 4000:
                chunks.append(''.join(current))
                current, units = [], 0
            current.append(char)
            units += size
        chunks.append(''.join(current) or '—')
        sent = None
        for i, chunk in enumerate(chunks):
            sent = await message.reply_text(chunk, parse_mode='', disable_web_page_preview=True,
                                            **(kwargs if i == len(chunks)-1 else {}))
        return sent

    async def callback(self, update, context):
        query = update.callback_query
        if not self.allowed(update, founder=False):
            return
        with suppress(Exception):
            await query.answer()
        if not isinstance(query.data, str):
            return
        if query.data.startswith('seha_money:'):
            if not self.allowed(update):
                return
            try:
                await self.money_callback(query, context)
            except MoneyEventHeld:
                with suppress(Exception):
                    await self.tell(query.message, MONEY_HOLD_MESSAGE)
            except Exception:
                with suppress(Exception):
                    await self.tell(query.message, 'تعذّر تأكيد الطلب أو النتيجة. راجع /expenses؛ لا تُعد إرسال واقعة الدفع قبل التحقق.')
            return
        if query.data == 'seha_ops:votes':
            route = self.route_resolver('votes')
            if route:
                try:
                    await route(update, context)
                except Exception:
                    with suppress(Exception):
                        await self.tell(query.message, 'تعذّر عرض Votes. استخدم /votes؛ لم يُرسل أي تصويت من القائمة.')
                return
            await self.tell(query.message, 'Votes / تقييم الأخبار: استخدم /votes لفتح المسودات؛ أزرار التصويت الأصلية متاحة لكل أعضاء المجموعة. الإعجاب قد ينشر والتجاهل قد يحذف نهائيًا.')
            return
        name = query.data.removeprefix('seha_ops:')
        if name in ('tasks', 'waiting', 'addtask', 'plans', 'expenses', 'report'):
            await self.command(name, update, context)

    async def command(self, name, update, context):
        if not self.allowed(update, founder=name != 'ops'):
            return
        message, actor = update.effective_message, update.effective_user.id
        try:
            args = getattr(context, 'args', None) or []
            if name == 'ops':
                labels = [('المهام','tasks'), ('بانتظاري','waiting'), ('إضافة مهمة','addtask'),
                          ('الخطط والموافقات','plans'), ('Votes / تقييم الأخبار','votes'),
                          ('المصروفات','expenses'), ('التقرير','report')]
                buttons = [self.button(label, callback_data='seha_ops:' + route) for label, route in labels]
                await self.tell(message, 'عمليات صحة رادار — الإدارة للمؤسسين؛ Votes لجميع الأعضاء.',
                                reply_markup=self.markup([buttons[i:i+2] for i in range(0, len(buttons), 2)]))
                return
            if name == 'addtask' and (not args or getattr(update, 'callback_query', None)):
                text = 'إضافة: /addtask {"title":"عنوان","executor":"Hermes","waiting_on":"Fayaa","next_action":"الخطوة"}\nتحديث: /taskupdate {"id":"ID","revision":1,"changes":{"status":"done","evidence":"الرابط"}}'
            elif name == 'plans':
                route = self.route_resolver('plans')
                if route:
                    await route(update, context)
                    return
                text = 'الخطط والموافقات الأصلية: استخدم /plans لعرض الخطط ثم /plan PLAN_ID لبطاقة الموافقة الكاملة. لا تُنفذ الموافقة عملًا تلقائيًا.'
            elif name == 'report':
                if self.report_renderer is None:
                    from .reports import render_report
                    text = render_report(self.store)
                else:
                    text = self.report_renderer(self.store)
            elif name == 'addtask':
                payload = json.loads(' '.join(args))
                row = self.store.create_task(actor, **payload)
                text = f"حُفظت المهمة: {row['id']}"
            elif name == 'expense':
                payload = json.loads(' '.join(args))
                if not isinstance(payload, dict) or payload.get('payment_confirmed', False) is not False:
                    raise ValueError('use confirmation flow')
                payload['payment_confirmed'] = False
                row = self.store.add_expense(actor, **payload)
                text = f"حُفظت فاتورة غير مؤكدة الدفع: {row['id']}. استخدم /confirmexpense لتأكيد الدفع."
            elif name in ('confirmexpense', 'reimburse'):
                await self.propose(message, actor, context, json.loads(' '.join(args)), kind=name)
                return
            elif name == 'expenses':
                text = ('تغطية السجلات المسجّلة فقط؛ الفراغ لا يعني صفر الإنفاق. لا تحويل عملات.\n'
                        + self.frozen(self.store.expense_summary()) + '\nالفواتير:\n'
                        + self.frozen(self.store.list_expenses()) + '\nالسداد بين المؤسسين:\n'
                        + self.frozen(self.store.list_reimbursements())
                        + '\n/expense {"vendor":"host","invoice_id":"I1","amount":"10.00","currency":"SAR"}'
                        + '\n/confirmexpense {"expense_id":"ID","payer":"Fayaa","paid_on":"YYYY-MM-DD","evidence":"receipt"}'
                        + '\n/reimburse {"from_founder":"Dab","to_founder":"Fayaa","amount":"5","currency":"SAR","paid_on":"YYYY-MM-DD","evidence":"receipt","reference":"R1"}')
            elif name == 'taskupdate':
                payload = json.loads(' '.join(args))
                row = self.store.update_task(actor, payload['id'], payload['changes'], payload['revision'])
                text = f"حُدّثت المهمة: {row['id']} r{row['revision']}"
            elif name in ('tasks', 'waiting'):
                rows = self.store.list_tasks(waiting_on=FOUNDERS[actor]) if name == 'waiting' else self.store.list_tasks()
                text = '\n\n'.join(f"{r['id']} r{r['revision']} — {r['title']}\n{r['status']} | ينتظر: {r.get('waiting_on') or '—'}\nالتالي: {r.get('next_action') or '—'}" for r in rows) or 'لا توجد مهام.'
            else:
                text = 'أمر غير متاح.'
        except MoneyEventHeld:
            text = MONEY_HOLD_MESSAGE
        except Exception:
            text = 'تعذّر حفظ الطلب. تحقق من JSON والحقول والإصدار؛ استخدم /ops للمساعدة.'
        with suppress(Exception):
            await self.tell(message, text)
