"""Isolated acceptance: fixture | verify | verify-recovery | persistence-save | persistence-check.

Use compose.fast-track.yml after compose.smoke.yml, worker held. Only synthetic
HTTP/model/Telegram traffic; Ghost and the renderer are real. Recreate stores
between persistence-save and persistence-check; never remove retained volumes.
"""
import json
import os
from pathlib import Path
import sys

STATE = Path('/home/epinews/fast-track-smoke.json')
PREFIX = 'epinews-smoke-fast-track-20261017'
BODY = 'هذا نص اصطناعي لاختبار النشر المباشر، وليس خبراً حقيقياً.\n\nتتحقق التجربة من حفظ المصدر والرابط دون صور أو ادعاءات طبية.'


def fixture():
    from datetime import date, timedelta
    from http.server import ThreadingHTTPServer
    from urllib.parse import urlsplit
    from ghost_fixture import ArabicHandler

    class Handler(ArabicHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path.startswith('/fast-track/'):
                kind = path.rsplit('/', 1)[-1]
                if kind == 'rejected':
                    return self.reply(403, {'error': 'Synthetic fetch rejection'})
                dates = {'old': '2019-01-02', 'future': (date.today() + timedelta(days=30)).isoformat()}
                meta = f'<meta property="article:published_time" content="{dates[kind]}">' if kind in dates else ''
                text = ('SYNTHETIC SMOKE SOURCE. This invented laboratory reports a synthetic milestone. '
                        'This is saved evidence for an isolated integration test, not actual news. ') * 4
                if kind == 'paywall':
                    text = 'Subscribe to read the full article. ' + text
                return self.reply(200, f'<!doctype html><html><head>{meta}<title>Synthetic source</title></head>'
                                  f'<body><article><h1>SYNTHETIC SMOKE SOURCE {kind}</h1><p>{text}</p></article></body></html>',
                                  'text/html; charset=utf-8')
            super().do_GET()

        def reply(self, status, value, content_type='application/json'):
            if self.path == '/v1/chat/completions' and status == 200:
                value['choices'][0]['message']['content'] = json.dumps({
                    'headline': 'خبر اصطناعي للتحقق من النشر المباشر', 'body': BODY, 'column_id': 1})
                type(self).model_requests += 1
                # Bypass the older fixture's extra paragraph transformation.
                from fixture import Handler as Base
                return Base.reply(self, status, value, content_type)
            super().reply(status, value, content_type)

    ThreadingHTTPServer(('0.0.0.0', 8090), Handler).serve_forever()


def acceptance(mode):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from datetime import date, datetime
    from zoneinfo import ZoneInfo
    import importlib.util
    import sqlite3
    from types import SimpleNamespace as NS
    from unittest.mock import AsyncMock, patch
    from urllib.parse import urlsplit
    import httpx
    import ghost_smoke
    from newsletter import digest, publication, worker
    from newsletter.db import connect
    from test_hermes_voting import telegram_modules

    assert os.getenv('SMOKE_VOLUME_PREFIX') == PREFIX, 'Fresh designated smoke volumes only'
    os.umask(0o077)
    credentials = json.loads(ghost_smoke.STATE.read_text()) if ghost_smoke.STATE.exists() else ghost_smoke.setup()
    spec = importlib.util.spec_from_file_location('fast_track_plugin', '/deployment/hermes-seha-voting/__init__.py')
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    plugin.CHAT_ID = -123456
    class LocalAPI:
        def request(self, method, path, payload):
            assert path.startswith('/api/telegram/fast-track')
            response = httpx.request(method, 'http://backend:8000' + path, json=payload,
                headers={'Authorization': 'Bearer smoke-telegram-token'}, timeout=30)
            assert response.status_code == 200, f'Local API HTTP {response.status_code}'
            return response.json()

        async def __call__(self, method, path, payload=None):
            return self.request(method, path, payload)

    api = LocalAPI()
    voting = plugin.Voting('/home/epinews', 'https://smoke.invalid', api, None, None)
    sent = []

    async def send(**kwargs):
        assert kwargs['chat_id'] == -123456 and kwargs['parse_mode'] is None
        sent.append(kwargs['text'])
        return NS(message_id=10000 + len(sent))

    bot = NS(id=123, get_chat_member=AsyncMock(return_value=NS(status='member')), send_message=send)

    def sql(query, args=()):
        with connect() as db:
            return db.execute(query, args).fetchall()

    def item(name):
        values = api.request('GET', '/api/telegram/fast-track?bot_id=123&telegram_chat_id=-123456&message_id=701', None)['items']
        return next(value for value in values if value['url'].split('?')[0].endswith('/' + name))

    def posts(story_id):
        row = sql('SELECT * FROM newsletter_publications WHERE story_id=%s', (story_id,))[0]
        with httpx.Client(timeout=30) as client:
            return publication.request(client, 'GET', '', params={
                'filter': 'tag:' + publication.identity_tag(row), 'limit': 'all', 'formats': 'html,lexical', 'include': 'tags'})

    def snapshot():
        result = {}
        for table in ('newsletter_fast_track', 'newsletter_jobs', 'newsletter_stories', 'newsletter_publications', 'newsletter_events'):
            result[table] = sql(f'SELECT to_jsonb(t) AS data FROM {table} t ORDER BY to_jsonb(t)::text')
        result['digests'] = sql('SELECT to_jsonb(t) AS data FROM newsletter_digests t ORDER BY id')
        with httpx.Client(timeout=30) as client:
            result['ghost_digests'] = {str(row['id']): publication.request(client, 'GET', row['ghost_id'] + '/',
                params={'formats': 'html,lexical', 'include': 'tags'}) for row in sql(
                    'SELECT id,ghost_id FROM newsletter_digests WHERE ghost_id IS NOT NULL ORDER BY id')}
        result['ghost'] = {str(row['id']): posts(row['id']) for row in sql('SELECT id FROM newsletter_stories ORDER BY id')}
        with sqlite3.connect(voting.database) as db:
            result['sqlite'] = {t: db.execute(f'SELECT * FROM {t} ORDER BY rowid').fetchall()
                                for t in ('source_messages', 'source_intake', 'source_replies')}
        return json.loads(json.dumps(result, default=str))

    with patch.dict(os.environ, {'GHOST_ADMIN_API_KEY': credentials['key'], 'GHOST_PUBLISHING_ENABLED': 'true',
            'GHOST_PUBLIC_URL': 'http://localhost:19080', 'EPINEWS_GHOST_ONLY': 'true',
            'EPINEWS_REQUIRE_APPROVAL': 'true', 'IMAGE_API_KEY': 'smoke-image-key'}):
        if mode == 'verify-recovery':
            state = json.loads(STATE.read_text())
            assert not state.get('recovery_verified'), 'Recovery fixtures already verified'
            current = api.request('POST', '/api/telegram/fast-track', {
                'bot_id': 123, 'telegram_user_id': 456, 'telegram_chat_id': -123456,
                'message_id': 702, 'url': 'http://11.203.0.2:8090/fast-track/expired'})
            real_generate = worker.generate_story
            def expire(job, columns):
                story = real_generate(job, columns)
                with connect() as db:
                    db.execute("UPDATE newsletter_jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (job['id'],))
                return story
            with patch.object(worker, 'generate_story', side_effect=expire):
                assert worker.process_one(current['job_id'], fast_track_only=True)
            saved = sql('SELECT * FROM newsletter_jobs WHERE id=%s', (current['job_id'],))[0]
            assert saved['status'] == 'processing' and saved['raw_content'] and saved['article_captured_at']
            assert not sql('SELECT id FROM newsletter_stories WHERE job_id=%s', (current['job_id'],))
            with connect() as db:
                worker.recover_claims(db)
                db.execute('UPDATE newsletter_jobs SET available_at=now() WHERE id=%s', (current['job_id'],))
            with patch.object(worker, 'render_page', side_effect=AssertionError('Lease recovery refetched evidence')):
                assert worker.process_one(current['job_id'], fast_track_only=True)
            recovered = sql('SELECT * FROM newsletter_jobs WHERE id=%s', (current['job_id'],))[0]
            assert recovered['status'] == 'complete' and recovered['attempts'] == 2
            assert recovered['raw_content'] == saved['raw_content']
            story_id = sql('SELECT id FROM newsletter_stories WHERE job_id=%s', (current['job_id'],))[0]['id']
            assert publication.process_publication(story_id) and len(posts(story_id)) == 1
            old_id = state['fixtures']['old']['story_id']
            with patch.dict(os.environ, {'LLM_API_KEY': ''}):
                issue = digest.build_digest(date(2019, 1, 6))
            assert issue['status'] == 'delivered' and issue['story_count'] == 1
            assert [entry['id'] for entry in issue['selection_inputs']['stories']] == [old_id]
            with httpx.Client(timeout=30) as client:
                remote = publication.request(client, 'GET', issue['ghost_id'] + '/', params={'formats': 'html'})[0]
            assert remote['status'] == 'draft' and BODY.split('\n\n')[0] in remote['html']
            assert 'http://11.203.0.2:8090/fast-track/old' in remote['html']
            assert '2019-01-02' in remote['html']
            with connect() as db:
                current_week = digest.epi_week(digest.local_today())
                selected = digest.stories_for(db, current_week[2], current_week[3])
            assert old_id not in [entry['id'] for entry in selected]
            assert state['fixtures']['future']['story_id'] not in [entry['id'] for entry in selected]
            assert state['fixtures']['missing']['story_id'] in [entry['id'] for entry in selected]
            state['recovery_verified'] = True
            state['checkpoint'] = snapshot()
            STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
            print('PASS: expired generation lease fencing/recovery reuses saved renderer evidence; real historical weekly Ghost draft includes full content/citation/source date; old/future excluded from current week')
            return
        if mode != 'verify':
            state = json.loads(STATE.read_text())
            assert snapshot() == state['checkpoint'], 'SQL/Ghost/plugin persistence changed'
            for name in ('old', 'missing', 'lost'):
                current = item(name)
                assert current['status'] == 'published'
                assert not worker.process_one(current['job_id'], fast_track_only=True)
                assert not publication.process_publication(current['story_id'])
            assert snapshot() == state['checkpoint'], 'Completed replay changed durable state'
            print('PASS:', mode, 'exact PostgreSQL/Ghost/SQLite content and replay preservation')
            return

        assert not STATE.exists(), 'Fresh fixtures required'
        names = ('old', 'missing', 'future', 'lost', 'model-failure', 'paywall', 'rejected')
        urls = ['http://11.203.0.2:8090/fast-track/' + name for name in names]
        assert all(row['article_url'] in urls for row in sql('SELECT article_url FROM newsletter_jobs')), 'Unrelated queue present'
        message = NS(message_id=701, text='#source ' + '\n'.join(urls + [urls[0]]), caption=None,
                     entities=[], caption_entities=[], edit_date=None, sender_chat=None, chat=NS(id=-123456))
        actor = NS(id=456, is_bot=False)
        update = NS(message=message, effective_message=message, effective_user=actor, callback_query=None)
        with patch.dict(sys.modules, telegram_modules()):
            asyncio.run(voting.source(update, NS(bot=bot)))
            asyncio.run(voting.source_tick(bot, lambda: True))
        assert len(sql('SELECT id FROM newsletter_fast_track')) == 7
        assert bot.get_chat_member.await_count == 1
        with sqlite3.connect(voting.database) as db:
            assert db.execute("SELECT count(*) FROM source_replies WHERE phase='accepted' AND state='sent'").fetchone()[0] == 7
        state = {'fixtures': {}}

        for name in names:
            current = item(name)
            if name == 'model-failure':
                httpx.post('http://fixture:8090/control', json={'fail': True}).raise_for_status()
            try:
                job = sql('SELECT * FROM newsletter_jobs WHERE id=%s', (current['job_id'],))[0]
                if job['status'] == 'pending':
                    with patch.object(worker, 'screen', side_effect=AssertionError('Manual classifier gate')):
                        assert worker.process_one(current['job_id'], fast_track_only=True)
            finally:
                httpx.post('http://fixture:8090/control', json={'fail': False}).raise_for_status()
            job = sql('SELECT * FROM newsletter_jobs WHERE id=%s', (current['job_id'],))[0]
            if name in ('model-failure', 'paywall', 'rejected'):
                assert job['status'] == 'failed' and job['attempts'] == 1
                assert job['article_captured_at'] is not None if name == 'model-failure' else job['article_captured_at'] is None
                assert not sql('SELECT id FROM newsletter_stories WHERE job_id=%s', (current['job_id'],))
                continue
            assert job['status'] == 'complete' and 'SYNTHETIC SMOKE SOURCE' in job['raw_content']
            assert job['article_captured_at'] is not None
            current = item(name)
            story_id = current['story_id']
            if name == 'lost' and current['status'] == 'publishing':
                real = publication.request
                def lose_response(client, method, *args, **kwargs):
                    result = real(client, method, *args, **kwargs)
                    if method == 'POST':
                        raise publication.GhostError('Synthetic lost Ghost response')
                    return result
                with patch.object(publication, 'request', side_effect=lose_response):
                    assert publication.process_publication(story_id)
                assert item(name)['status'] == 'uncertain' and len(posts(story_id)) == 1
                with connect() as db:
                    db.execute('UPDATE newsletter_publications SET available_at=now() WHERE story_id=%s', (story_id,))
                def readonly(client, method, *args, **kwargs):
                    assert method == 'GET', 'Lost response must reconcile without mutation'
                    return real(client, method, *args, **kwargs)
                with patch.object(publication, 'request', side_effect=readonly):
                    assert publication.process_publication(story_id)
            elif current['status'] == 'publishing':
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(pool.map(lambda _: publication.process_publication(story_id), range(2)))
                assert any(results)
            current = item(name)
            remote = posts(story_id)
            assert current['status'] == 'published' and len(remote) == 1, current
            post = remote[0]
            assert post['status'] == 'published' and post['feature_image'] is None
            assert urls[names.index(name)] in post['html'] and BODY.split('\n\n')[0] in post['html']
            assert BODY.split('\n\n')[1] in post['html']
            assert len(post['title']) <= 90
            assert post['published_at'].startswith(job['source_published_at'].isoformat()) if job['source_published_at'] else (
                datetime.fromisoformat(post['published_at'].replace('Z', '+00:00')).astimezone(
                    ZoneInfo('Asia/Riyadh')).date() == digest.local_today())
            public = httpx.get('http://ui:8080' + urlsplit(post['url']).path, timeout=30)
            assert public.status_code == 200 and BODY.split('\n\n')[0] in public.text
            day = job['source_published_at'] or digest.local_today()
            with connect() as db:
                selected = digest.stories_for(db, day, day)
            assert story_id in [entry['id'] for entry in selected]
            chosen = next(entry for entry in selected if entry['id'] == story_id)
            assert chosen['news_date'] == day.isoformat() and chosen['source_url'] == urls[names.index(name)]
            assert BODY.split('\n\n')[0] in chosen['body']
            state['fixtures'][name] = {'story_id': story_id, 'url': post['url']}

        # A process restart must reuse evidence after model failure, then publish.
        failed = item('model-failure')
        with connect() as db:
            db.execute('UPDATE newsletter_jobs SET available_at=now() WHERE id=%s', (failed['job_id'],))
        with patch.object(worker, 'render_page', side_effect=AssertionError('Saved evidence refetched')):
            assert worker.process_one(failed['job_id'], fast_track_only=True)
        assert publication.process_publication(item('model-failure')['story_id'])
        assert item('model-failure')['status'] == 'published'
        with sqlite3.connect(voting.database) as db:
            db.execute('UPDATE source_intake SET retry_at=0')
        with patch.dict(sys.modules, telegram_modules()):
            voting = plugin.Voting('/home/epinews', 'https://smoke.invalid', api, None, None)
            asyncio.run(voting.source_tick(bot, lambda: True))
        with sqlite3.connect(voting.database) as db:
            assert db.execute("SELECT count(*) FROM source_replies WHERE phase='published' AND state='sent'").fetchone()[0] == 5
        assert not sql('SELECT id FROM newsletter_sources'), 'Manual intake created watches/sources'
        assert not sql('SELECT id FROM newsletter_assessments'), 'Manual lane invoked Jev'
        assert httpx.get('http://fixture:8090/health').json()['image_requests'] == 0
        state['checkpoint'] = snapshot()
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
        print('PASS: seven-URL native plugin intake; real renderer, saved evidence, synthetic Arabic model, real direct Ghost publication; old/missing/future dates; paywall/fetch/model failure; concurrent delivery; lost-response read-only reconciliation; digest eligibility; plugin restart/results; no images/watches/Jev')
        print('PUBLIC LAYOUT URL:', state['fixtures']['missing']['url'])


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) == 2 else ''
    assert mode in ('fixture', 'verify', 'verify-recovery', 'persistence-save', 'persistence-check')
    fixture() if mode == 'fixture' else acceptance(mode)
