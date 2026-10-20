"""Acquisition acceptance: fixture | verify | persistence-save | persistence-check.

Use compose.smoke.yml, compose.fast-track.yml and compose.acquisition.yml,
in that order. The coordinator owns service lifecycle;
this script never starts/stops/recreates services. Model and Telegram are
synthetic; article rendering, PostgreSQL, native plugin SQLite and Ghost are real.
"""
import json
import os
from pathlib import Path
import sys

PREFIX = 'epinews-smoke-acquisition-20261020'
STATE = Path('/home/epinews/acquisition-smoke.json')
PLUGIN_STATE = '/home/epinews/acquisition-plugin'
URL = 'http://11.203.0.2:8090/fast-track/missing'
ORIGIN = 'http://localhost:19081'


def acceptance(mode):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timezone
    import importlib.util
    import secrets
    import sqlite3
    from types import SimpleNamespace as NS
    from unittest.mock import AsyncMock, patch
    from urllib.parse import urlsplit
    from uuid import uuid4

    import httpx
    import ghost_smoke
    from check_fast_track_real import BODY
    from newsletter import publication, worker
    from newsletter.db import connect
    from newsletter.services import ServiceError
    from test_hermes_voting import telegram_modules

    assert os.getenv('SMOKE_VOLUME_PREFIX') == PREFIX, 'Designated acquisition smoke volumes only'
    os.umask(0o077)
    if ghost_smoke.STATE.exists():
        credentials = json.loads(ghost_smoke.STATE.read_text())
    else:
        assert mode == 'verify', 'Ghost setup must already exist'
        with httpx.Client(headers={'Origin': ORIGIN, 'Host': 'localhost:19081',
                                   'X-Forwarded-Proto': 'http'}, timeout=30) as client:
            ghost = ghost_smoke.ghost
            assert not ghost(client, 'GET', 'authentication/setup/')['setup'][0]['status']
            password = secrets.token_urlsafe(36)
            ghost(client, 'POST', 'authentication/setup/', {'setup': [{'name': 'Smoke owner',
                'email': 'owner@example.test', 'password': password, 'blogTitle': 'رادار صحة'}]})
            ghost(client, 'POST', 'session/', {'username': 'owner@example.test', 'password': password})
            ghost(client, 'PUT', 'settings/', {'settings': [
                {'key': 'locale', 'value': 'ar'}, {'key': 'members_signup_access', 'value': 'none'}]})
            ghost(client, 'PUT', 'themes/edition-epinews-ea97608/activate/')
            integration = ghost(client, 'POST', 'integrations/', {'integrations': [{'name': 'Acquisition smoke'}]})
            credentials = {'key': next(key['secret'] for key in integration['integrations'][0]['api_keys']
                                       if key['type'] == 'admin')}
        ghost_smoke.STATE.write_text(json.dumps(credentials))

    spec = importlib.util.spec_from_file_location('acquisition_plugin', '/deployment/hermes-seha-voting/__init__.py')
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    plugin.CHAT_ID = -123456
    calls, sent = [], []

    class LocalAPI:
        def request(self, method, path, payload=None, *, operator=False, expected=200):
            calls.append((method, path))
            token = os.environ['APP_TOKEN'] if operator else 'smoke-telegram-token'
            response = httpx.request(method, 'http://backend:8000' + path, json=payload,
                                     headers={'Authorization': 'Bearer ' + token}, timeout=30)
            assert response.status_code == expected, f'{method} {path}: HTTP {response.status_code}'
            return response.json()

        async def __call__(self, method, path, payload=None):
            assert path.startswith('/api/telegram/fast-track')
            return self.request(method, path, payload)

    api = LocalAPI()
    voting = plugin.Voting(PLUGIN_STATE, ORIGIN, api, None, None)

    async def send(**kwargs):
        assert kwargs['chat_id'] == -123456 and kwargs['parse_mode'] is None
        sent.append(kwargs['text'])
        return NS(message_id=11000 + len(sent))

    bot = NS(id=123, get_chat_member=AsyncMock(return_value=NS(status='member')), send_message=send)

    def sql(query, args=()):
        with connect() as db:
            return db.execute(query, args).fetchall()

    def job(job_id):
        return sql('SELECT * FROM newsletter_jobs WHERE id=%s', (job_id,))[0]

    def tick():
        with sqlite3.connect(voting.database) as db:
            db.execute('UPDATE source_intake SET retry_at=0 WHERE bot=123 AND chat=-123456')
        with patch.dict(sys.modules, telegram_modules()):
            asyncio.run(voting.source_tick(bot, lambda: True))

    def item():
        return api.request('GET', '/api/telegram/fast-track?acquisition_version=1'
                           '&bot_id=123&telegram_chat_id=-123456&message_id=801')['items'][0]

    def posts(story_id):
        row = sql('SELECT * FROM newsletter_publications WHERE story_id=%s', (story_id,))[0]
        with httpx.Client(timeout=30) as client:
            return publication.request(client, 'GET', '', params={'filter': 'tag:' + publication.identity_tag(row),
                'limit': 'all', 'formats': 'html,lexical', 'include': 'tags'})

    def snapshot(story_id):
        result = {table: sql(f'SELECT to_jsonb(t) AS data FROM {table} t ORDER BY to_jsonb(t)::text')
                  for table in ('newsletter_fast_track', 'newsletter_jobs', 'newsletter_stories',
                                'newsletter_publications', 'newsletter_events', 'newsletter_acquisition_recoveries')}
        result['ghost'] = posts(story_id)
        with sqlite3.connect(voting.database) as db:
            result['sqlite'] = {table: db.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall()
                                for table in ('cards', 'navigation', 'outbound',
                                              'source_messages', 'source_intake', 'source_replies')}
        return json.loads(json.dumps(result, default=str))

    environment = {'GHOST_ADMIN_API_KEY': credentials['key'], 'GHOST_PUBLISHING_ENABLED': 'true',
                   'GHOST_PUBLIC_URL': ORIGIN, 'EPINEWS_GHOST_ONLY': 'true', 'EPINEWS_REQUIRE_APPROVAL': 'true'}
    with patch.dict(os.environ, environment):
        if mode != 'verify':
            state = json.loads(STATE.read_text())
            assert snapshot(state['story_id']) == state['checkpoint'], 'PostgreSQL/Ghost/plugin SQLite changed'
            assert not worker.process_one(state['job_id'], fast_track_only=True)
            assert not publication.process_publication(state['story_id'])
            api.request('POST', f"/api/jobs/{state['job_id']}/acquisition/retry",
                        {'request_id': state['request_id']}, operator=True)
            assert snapshot(state['story_id']) == state['checkpoint'], 'Completed/recovery replay mutated state'
            assert item()['status'] == 'published' and len(posts(state['story_id'])) == 1
            print('PASS:', mode, 'exact PostgreSQL acquisition/recovery/events, Ghost and plugin SQLite; replay unchanged')
            return

        assert not STATE.exists(), 'Fresh acceptance state required'
        message = NS(message_id=801, text='#source ' + URL + ' ' + URL, caption=None,
                     entities=[], caption_entities=[], edit_date=None, sender_chat=None, chat=NS(id=-123456))
        update = NS(message=message, effective_message=message,
                    effective_user=NS(id=456, is_bot=False), callback_query=None)
        with patch.dict(sys.modules, telegram_modules()):
            asyncio.run(voting.source(update, NS(bot=bot)))
        tick()
        current = item()
        job_id = current['job_id']
        assert job(job_id)['acquisition_policy'] == 'telegram-acquisition-v1'
        assert len(sql('SELECT id FROM newsletter_fast_track WHERE message_id=801')) == 1
        legacy = api.request('GET', '/api/telegram/fast-track?bot_id=123&telegram_chat_id=-123456&message_id=801')['items'][0]
        assert set(current) == set(legacy) | {'phase', 'failure_code', 'retry_at', 'acquisition_attempts'}
        error = ServiceError('Synthetic timeout; private transport details')
        error.failure_code, error.retryable = 'timeout', True
        for attempt, delay in ((1, 30), (2, 120), (3, 0)):
            with connect() as db:
                db.execute('UPDATE newsletter_jobs SET available_at=now() WHERE id=%s', (job_id,))
            before = datetime.now(timezone.utc)
            with patch.object(worker, 'render_page', side_effect=error), patch.object(
                    worker, 'generate_story', side_effect=AssertionError('Acquisition spent generation')):
                assert worker.process_one(job_id, fast_track_only=True)
            saved = job(job_id)
            assert (saved['attempts'], saved['acquisition_attempts'], saved['acquisition_cycle_attempts']) == (0, attempt, attempt)
            assert delay - 1 <= (saved['available_at'] - before).total_seconds() < delay + 15
            assert not saved['raw_content'] and saved['article_captured_at'] is None
            assert item()['phase'] == ('acquisition_retry' if attempt < 3 else 'acquisition_failed')
            assert 'private transport details' not in item()['error']
            assert not worker.process_one(job_id, fast_track_only=True)
            tick()
        assert job(job_id)['status'] == 'retired'
        assert not sql("SELECT id FROM newsletter_events WHERE job_id=%s AND event='llm_started'", (job_id,))
        api.request('POST', f'/api/jobs/{job_id}/retry', operator=True, expected=409)
        request_id = str(uuid4())
        recovery = f'/api/jobs/{job_id}/acquisition/retry'
        api.request('POST', recovery, {'request_id': request_id}, expected=401)
        api.request('POST', recovery, {'request_id': request_id}, operator=True)
        api.request('POST', recovery, {'request_id': request_id}, operator=True)
        assert (job(job_id)['acquisition_attempts'], job(job_id)['acquisition_cycle_attempts']) == (3, 0)
        assert len(sql('SELECT * FROM newsletter_acquisition_recoveries WHERE job_id=%s', (job_id,))) == 1

        # Terminal local rows deliberately remain done after backend-only recovery.
        start = len(calls)
        tick()
        assert not any(path.startswith('/api/telegram/fast-track') for _, path in calls[start:])
        with sqlite3.connect(voting.database) as db:
            assert db.execute('SELECT state FROM source_intake WHERE message=801').fetchone()[0] == 'done'
            changed = db.execute("UPDATE source_intake SET state='accepted',retry_at=0 "
                                 "WHERE bot=123 AND chat=-123456 AND message=801 AND url=? AND state='done'", (URL,)).rowcount
            assert changed == 1
        start = len(calls)
        tick()
        assert calls[start:] and all(method == 'GET' for method, _ in calls[start:])

        real_generate = worker.generate_story
        def fail_after_capture(captured, columns):
            row = job(job_id)
            assert row['article_captured_at'] and 'SYNTHETIC SMOKE SOURCE' in row['raw_content']
            assert row['acquisition_method'] in ('browser', 'http') and row['acquisition_phase'] == 'generation'
            assert row['attempts'] == 1 and row['acquisition_attempts'] == 4
            raise ServiceError('Synthetic first generation failure after durable capture')

        with patch.object(worker, 'generate_story', side_effect=fail_after_capture):
            assert worker.process_one(job_id, fast_track_only=True)
        captured = job(job_id)
        assert captured['status'] == 'failed' and captured['article_captured_at']
        tick()
        with connect() as db:
            db.execute('UPDATE newsletter_jobs SET available_at=now() WHERE id=%s', (job_id,))
        with patch.object(worker, 'render_page', side_effect=AssertionError('Saved capture refetched')), \
                patch.object(worker, 'generate_story', wraps=real_generate) as generate:
            with ThreadPoolExecutor(max_workers=2) as pool:
                assert sum(pool.map(lambda _: worker.process_one(job_id, fast_track_only=True), range(2))) == 1
            assert generate.call_count == 1
        saved = job(job_id)
        assert (saved['status'], saved['attempts'], saved['acquisition_attempts']) == ('complete', 2, 4)
        assert saved['raw_content'] == captured['raw_content'] and saved['article_captured_at'] == captured['article_captured_at']
        current = item()
        story_id = current['story_id']
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert any(pool.map(lambda _: publication.process_publication(story_id), range(2)))
        remote = posts(story_id)
        assert len(remote) == 1 and remote[0]['status'] == 'published'
        assert URL in remote[0]['html'] and all(part in remote[0]['html'] for part in BODY.split('\n\n'))
        assert remote[0]['feature_image'] is None and len(remote[0]['title']) <= 90
        public = httpx.get('http://ui:8080' + urlsplit(remote[0]['url']).path, timeout=30)
        assert public.status_code == 200 and BODY.split('\n\n')[0] in public.text
        tick()
        # Restart plugin from persisted SQLite; terminal replies must not repeat.
        voting = plugin.Voting(PLUGIN_STATE, ORIGIN, api, None, None)
        count = len(sent)
        tick()
        assert len(sent) == count
        with sqlite3.connect(voting.database) as db:
            assert db.execute("SELECT count(*) FROM source_replies WHERE phase='published' AND state='sent'").fetchone()[0] == 1
        before = job(job_id)
        for message_id in (801, 802):
            repeated = api.request('POST', '/api/telegram/fast-track?acquisition_version=1', {
                'bot_id': 123, 'telegram_user_id': 456, 'telegram_chat_id': -123456,
                'message_id': message_id, 'url': URL + '#repeat'})
            assert repeated['job_id'] == job_id and repeated['story_id'] == story_id and repeated['status'] == 'published'
        assert job(job_id) == before and len(posts(story_id)) == 1
        api.request('POST', recovery, {'request_id': str(uuid4())}, operator=True, expected=409)
        assert not sql('SELECT id FROM newsletter_sources')
        assert not sql('SELECT id FROM newsletter_assessments')
        assert httpx.get('http://fixture:8090/health').json()['image_requests'] == 0
        state = {'job_id': job_id, 'story_id': story_id, 'request_id': request_id,
                 'publication_url': remote[0]['url'], 'checkpoint': snapshot(story_id)}
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
        print('PASS: 3 acquisition failures/30+120 delays/zero generation; authenticated idempotent recovery; '
              'real renderer capture saved before generation; 2 generation attempts reuse capture; concurrent workers/delivery; '
              'exactly one real public Ghost post; repeated URL identity; synthetic native plugin replies/restart')
        print('GAP VERIFIED: backend-only recovery does not re-arm terminal plugin intake; explicitly scoped SQLite re-arm uses GET only')
        print('PUBLIC URL:', state['publication_url'])


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) == 2 else ''
    assert mode in ('fixture', 'verify', 'persistence-save', 'persistence-check')
    if mode == 'fixture':
        from check_fast_track_real import fixture
        fixture()
    else:
        acceptance(mode)
