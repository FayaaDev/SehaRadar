"""Retained epinews-smoke only: real finish/API/Ghost, synthetic Telegram SDK/transport.

Mount repository /workspace and backend /app/newsletter; use
PYTHONPATH=/app:/workspace/tests/newsletter. Modes: verify, persistence-save,
persistence-check (the caller recreates services with retained attachments).
No lifespan, ingestion, model calls, activation, or publication queue processing.
"""

import asyncio
import inspect
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

import check_telegram_feedback_real as helper
from newsletter import db as database, publication
from newsletter.db import connect
from test_hermes_voting import Button, Markup, plugin, telegram_modules


STATE = Path('/home/epinews/telegram-announcements-smoke.json')
HOME = Path('/home/epinews/telegram-announcements-smoke')
TITLE = 'SYNTHETIC Telegram announcement verification — ليس خبراً حقيقياً'
NAMES = ('draft', 'published', 'scheduled', 'deleted', 'unmanaged')


def post(owner, state, name):
    return helper.native(owner, state, 'GET',
        f'/ghost/api/admin/posts/{state["fixtures"][name]["id"]}/?formats=lexical,html')['posts'][0]


def snapshots(owner, state):
    values = {name: post(owner, state, name) for name in NAMES if name != 'deleted'}
    helper.native(owner, state, 'GET',
        f'/ghost/api/admin/posts/{state["fixtures"]["deleted"]["id"]}/', 404)
    return values


def sql_snapshot(state):
    ids = [v['id'] for v in state['fixtures'].values()]
    with connect() as db:
        return {table: db.execute(f'SELECT to_jsonb(t) AS data FROM {table} t '
            f'WHERE {column}=ANY(%s) ORDER BY {column}', (ids,)).fetchall()
            for table, column in (('newsletter_telegram_announcements', 'ghost_post_id'),
                                  ('newsletter_publications', 'ghost_id'))}


def local_snapshot(voting):
    with sqlite3.connect(voting.database) as db:
        db.row_factory = sqlite3.Row
        return {table: [dict(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY rowid')]
                for table in ('cards', 'outbound')}


def fixtures(owner, state):
    assert not state.get('fixtures'), 'Fixtures already exist; never reset delivery barriers'
    # Execute only the exact additive announcement DDL, never initialize()/activation.
    source = inspect.getsource(database)
    with connect() as db:
        for prefix in ('CREATE TABLE IF NOT EXISTS newsletter_telegram_announcements (',
                       'CREATE INDEX IF NOT EXISTS newsletter_telegram_announcements_pending'):
            statement = prefix + source.split(prefix, 1)[1].split(';', 1)[0]
            db.execute(statement)
        assert not db.execute('SELECT 1 FROM newsletter_telegram_announcements WHERE status=\'pending\'').fetchone(), \
            'Unrelated pending announcements: refuse to drain them'
    for name in NAMES:
        value = helper.native(owner, state, 'POST', '/ghost/api/admin/posts/?source=html', 201,
            json={'posts': [{'title': TITLE, 'status': 'draft',
                'html': '<p>نص اصطناعي محفوظ للتحقق فقط.</p><p>Second paragraph.</p>',
                'tags': [{'name': 'synthetic-telegram-announcements'}]}]})['posts'][0]
        fixture = state.setdefault('fixtures', {})[name] = {'id': value['id']}
        helper.save(state)
        if name == 'unmanaged':
            continue
        token = uuid4()
        with connect() as db:
            story = helper.AssessmentSchemaTests.story(None, db)
            fixture['story_id'] = story['id']
            db.execute('UPDATE newsletter_stories SET headline=%s WHERE id=%s', (TITLE, story['id']))
            db.execute('UPDATE newsletter_sources SET title=%s,enabled=false WHERE id='
                       '(SELECT source_id FROM newsletter_jobs WHERE id=%s)', (TITLE, story['job_id']))
            db.execute("""INSERT INTO newsletter_publications
                (story_id,integration_id,ghost_status,status,claim_token,lease_until)
                VALUES (%s,%s,'draft','processing',%s,now()+interval '5 minutes')""",
                (story['id'], uuid4(), token))
            row = db.execute('SELECT p.*,s.job_id FROM newsletter_publications p '
                'JOIN newsletter_stories s ON s.id=p.story_id WHERE p.story_id=%s', (story['id'],)).fetchone()
            # Real first-delivery finish with a valid live claim, not an ingestion test.
            # Its announcement and delivery changes must roll back together.
            if name == 'draft':
                class Rollback(Exception):
                    pass
                try:
                    with db.transaction():
                        publication.finish(db, row, token, value)
                        assert db.execute('SELECT 1 FROM newsletter_telegram_announcements '
                                          'WHERE ghost_post_id=%s', (value['id'],)).fetchone()
                        raise Rollback
                except Rollback:
                    pass
                assert not db.execute('SELECT 1 FROM newsletter_telegram_announcements '
                                      'WHERE ghost_post_id=%s', (value['id'],)).fetchone()
                assert db.execute('SELECT delivered_at FROM newsletter_publications WHERE story_id=%s',
                                  (story['id'],)).fetchone()['delivered_at'] is None
            publication.finish(db, row, token, value)
            publication.finish(db, row, token, value)  # stale claim cannot enqueue again
            delivered = db.execute('SELECT * FROM newsletter_publications WHERE story_id=%s',
                                   (story['id'],)).fetchone()
            assert delivered['delivered_at'] and delivered['ghost_id'] == value['id']
            assert delivered['status'] == 'published' and delivered['claim_token'] is None
        helper.save(state)
        if name in ('published', 'scheduled'):
            changes = {'updated_at': value['updated_at'], 'status': name}
            if name == 'scheduled':
                changes['published_at'] = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
            helper.native(owner, state, 'PUT', f'/ghost/api/admin/posts/{value["id"]}/',
                          json={'posts': [changes]})
        elif name == 'deleted':
            helper.native(owner, state, 'DELETE', f'/ghost/api/admin/posts/{value["id"]}/', 204)


async def exercise(owner, bot, state, mode):
    ids = {v['id'] for v in state['fixtures'].values()}
    calls = []

    async def request(method, path, payload=None):
        assert path == '/api/telegram/announcements' or path.split('/')[-2] in ids, 'Unscoped API request'
        response = bot.request(method, path, **({'json': payload} if payload is not None else {}))
        value = helper.checked(response)
        if path == '/api/telegram/announcements':
            assert set(value['posts']) <= ids, 'Refuse unrelated pending announcements'
        calls.append((method, path, payload))
        return value

    def restart():
        return plugin.Voting(HOME, helper.ORIGIN, request, Button, Markup)

    voting = restart()
    before = snapshots(owner, state)
    pg_before = sql_snapshot(state)
    sent = []
    attached = []

    async def send(**kwargs):
        local = local_snapshot(voting)
        row = next(r for r in local['outbound'] if r['post'] == state['fixtures']['draft']['id'])
        assert row['state'] == 'sending' and row['message'] is None
        with connect() as db:
            claim = db.execute('SELECT * FROM newsletter_telegram_announcements WHERE ghost_post_id=%s',
                               (row['post'],)).fetchone()
        assert claim['status'] == 'sending' and claim['token'] == row['token']
        assert kwargs == {'chat_id': helper.CHAT, 'text': voting.card(plugin.draft({
            'ghost_post_id': row['post'], 'story_id': state['fixtures']['draft']['story_id'],
            'title': before['draft']['title'], 'html': before['draft']['html'],
            'source_url': 'https://example.com/news', 'feedback': {'label': None, 'event_id': None}})),
            'parse_mode': None, 'disable_web_page_preview': True}
        sent.append(kwargs)
        return NS(message_id=123456701)

    async def attach(**kwargs):
        local = local_snapshot(voting)
        assert len(local['cards']) == 1
        card = local['cards'][0]
        assert (card['chat'], card['message'], card['bot'], card['post']) == (
            helper.CHAT, 123456701, 987, state['fixtures']['draft']['id'])
        assert kwargs['chat_id'] == card['chat'] and kwargs['message_id'] == card['message']
        buttons = [b for row in kwargs['reply_markup'].inline_keyboard for b in row]
        assert [b.text for b in buttons] == ['👍', '👎', 'نشر']
        assert [b.callback_data for b in buttons] == [
            f'seha_vote:{card["nonce"]}:{action}' for action in ('like', 'ignore', 'publish')]
        attached.append(card)

    transport = NS(id=987, send_message=AsyncMock(side_effect=send),
                   edit_message_reply_markup=AsyncMock(side_effect=attach))
    with patch.dict(sys.modules, telegram_modules()):
        await voting.announcement_tick(transport, lambda: True)
        if mode == 'verify':
            assert len(sent) == len(attached) == 1
            assert snapshots(owner, state) == before, 'Announcement mutated native Ghost content'
            current = post(owner, state, 'draft')
            assert current['title'] == TITLE
            helper.native(owner, state, 'PUT', f'/ghost/api/admin/posts/{current["id"]}/?source=html',
                json={'posts': [{'updated_at': current['updated_at'], 'title': TITLE + ' edited',
                    'html': '<p>تعديل تحريري اصطناعي محفوظ.</p>',
                    'tags': [{'name': 'synthetic-telegram-announcements-edited'}]}]})
            before = snapshots(owner, state)
        else:
            assert not sent and not attached, 'Restart resent a card or keyboard'
        voting = restart()
        await voting.announcement_tick(transport, lambda: True)
        await voting.announcement_tick(transport, lambda: True)
    assert len(sent) == (1 if mode == 'verify' else 0), 'Duplicate announcement'
    assert snapshots(owner, state) == before, 'Bot changed title/content/lexical/tags/native fields'
    pg = sql_snapshot(state)
    assert pg['newsletter_publications'] == pg_before['newsletter_publications']
    rows = {r['data']['ghost_post_id']: r['data'] for r in pg['newsletter_telegram_announcements']}
    assert len(rows) == 4 and state['fixtures']['unmanaged']['id'] not in rows
    local = local_snapshot(voting)
    assert len(local['cards']) == 1 and len(local['outbound']) == 4
    for name in NAMES[:-1]:
        row = rows[state['fixtures'][name]['id']]
        outbound = next(r for r in local['outbound'] if r['post'] == row['ghost_post_id'])
        assert row['story_id'] == state['fixtures'][name]['story_id']
        if name == 'draft':
            assert row['status'] == 'sent' and row['message_id'] == 123456701
            assert row['receipts'] == {row['token']: {'status': 'sent', 'message_id': 123456701}}
            assert outbound['state'] == 'done' and outbound['attached'] == outbound['acknowledged'] == 1
            assert outbound['token'] == local['cards'][0]['nonce'] == row['token']
        else:
            assert row['status'] == outbound['state'] == 'skipped'
            assert row['message_id'] is None and row['receipts'] == {}
    assert os.stat(voting.database).st_mode & 0o777 == 0o600
    for value in before.values():
        for author in [*value['authors'], value['primary_author']]:
            author.pop('last_seen', None)
            author.pop('updated_at', None)
    current = {'pg': pg, 'sqlite': local, 'ghost': before}
    if mode == 'persistence-save':
        state['checkpoint'] = current
    elif mode == 'persistence-check':
        assert current == state['checkpoint'], 'PG/SQLite/native Ghost state changed across recreation'
    else:
        state['verified'] = True
    helper.save(state)
    print('PASS:', mode, 'real scoped finish/PG/API/Ghost; synthetic transport; one bound three-button card; '
          'published/scheduled/deleted skip; unmanaged ignored; native edits preserved; restart no duplicate')


def main():
    helper.guard()
    os.umask(0o077)
    mode = sys.argv[1] if len(sys.argv) == 2 else 'verify'
    assert len(sys.argv) <= 2 and mode in ('verify', 'persistence-save', 'persistence-check')
    assert helper.KEY_FILE.exists(), 'Dedicated cached smoke integration required'
    original = helper.STATE.read_bytes() if helper.STATE.exists() else None
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    with patch.object(helper, 'STATE', STATE), httpx.Client(
            base_url=helper.BASE, headers={'Origin': helper.ORIGIN}, timeout=30) as owner:
        helper.native(owner, state, 'POST', '/ghost/api/admin/session/', 201,
            json={'username': 'owner@example.test', 'password': 'GhostSmoke-LocalOnly-20261012!'})
        key = helper.integration_key(owner, state)
        with patch.dict(os.environ, {'EPINEWS_TELEGRAM_FEEDBACK_TOKEN': helper.TOKEN,
                'EPINEWS_TELEGRAM_CHAT_ID': str(helper.CHAT), 'GHOST_API_URL': 'http://ghost:2368',
                'GHOST_PUBLIC_URL': helper.ORIGIN, 'GHOST_ADMIN_API_KEY': key,
                'EPINEWS_REQUIRE_AUTH': 'true'}):
            bot = TestClient(helper.app_module.app, headers={'Authorization': 'Bearer ' + helper.TOKEN})
            try:
                if mode == 'verify':
                    fixtures(owner, state)
                else:
                    assert state.get('verified'), 'Run verify first'
                asyncio.run(exercise(owner, bot, state, mode))
            finally:
                bot.close()
    assert (helper.STATE.read_bytes() if helper.STATE.exists() else None) == original


if __name__ == '__main__':
    main()
