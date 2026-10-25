"""Isolated PDF acceptance: fixture | verify | persistence-save | persistence-check.

Use standalone compose.telegram-pdf.yml; lifecycle belongs to the caller. Telegram
objects/downloads and the model are synthetic; PDF extraction, API, PG, SQLite,
Ghost publication and image upload are real. Versioned synthetic identities retain
the earlier parser's acceptance evidence in the same isolated volumes.
"""
import hashlib
import json
import os
from pathlib import Path
import sys

PREFIX = os.environ.get('SMOKE_VOLUME_PREFIX')
STATE = Path('/home/epinews/telegram-pdf-pdfium2-real.json')
LEGACY_STATE = Path('/home/epinews/telegram-pdf-real.json')
PLUGIN_HOME = '/home/epinews/pdf-proxy-plugin'
SOURCE = 'https://example.org/isolated-pdf/pdfium2-5.14.0'


def scanned_pdf():
    """Real raster-only PDF page: visible image, no selectable text or OCR layer."""
    from io import BytesIO
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    image = DecodedStreamObject()
    image.set_data(b'\x80')
    image.update({NameObject('/Type'): NameObject('/XObject'), NameObject('/Subtype'): NameObject('/Image'),
                  NameObject('/Width'): NumberObject(1), NameObject('/Height'): NumberObject(1),
                  NameObject('/ColorSpace'): NameObject('/DeviceGray'), NameObject('/BitsPerComponent'): NumberObject(8)})
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/XObject'):
        DictionaryObject({NameObject('/Scan'): writer._add_object(image)})})
    stream = DecodedStreamObject()
    stream.set_data(b'q 400 0 0 400 72 200 cm /Scan Do Q')
    page[NameObject('/Contents')] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def acceptance(mode):
    import asyncio
    import importlib.metadata
    import logging
    import sqlite3
    import time
    from types import SimpleNamespace as NS
    from unittest.mock import AsyncMock, patch
    from urllib.parse import urlsplit

    import httpx
    import pymysql
    import ghost_smoke
    from check_fast_track_real import BODY
    from fixture import PNG
    from newsletter import publication, worker
    from newsletter.db import connect
    from test_hermes_voting import plugin, telegram_modules
    from test_telegram_pdf import pdf

    assert PREFIX in ('epinews-smoke-pdf-20261025', 'epinews-smoke-pdf-proxy-20261025'), 'Designated PDF volumes only'
    assert importlib.metadata.version('pypdfium2') == '5.14.0'
    assert importlib.metadata.version('pypdf') == '6.21.2'
    os.umask(0o077)
    plugin.log.addHandler(logging.FileHandler('/home/epinews/telegram-pdf-native.log'))
    plugin.log.propagate = False
    credentials = (json.loads(ghost_smoke.STATE.read_text()) if ghost_smoke.STATE.exists()
                   else ghost_smoke.setup())
    plugin.CHAT_ID = -123456
    sent, calls, files = [], [], {}

    class LocalAPI(plugin.API):
        def __init__(self):
            super().__init__('http://localhost:19080', 'smoke-telegram-token')
            # Isolated Compose HTTP transport; retain the real plugin serializer/opener.
            self.origin = 'http://ui:8080'

        def request(self, method, path, payload=None):
            assert path.startswith('/api/telegram/fast-track')
            calls.append((method, path, payload))
            return super().request(method, path, payload)

    api = LocalAPI()
    voting = plugin.Voting(PLUGIN_HOME, 'http://localhost:19080', api, None, None)

    async def send(**kwargs):
        assert kwargs['chat_id'] == -123456
        sent.append(kwargs)
        return NS(message_id=20000 + len(sent))

    async def get_file(file_id, **kwargs):
        raw = files[file_id]
        async def download(output, **kwargs):
            output.write(raw)
        return NS(file_size=len(raw), download_to_memory=download)

    bot = NS(id=123, get_chat_member=AsyncMock(return_value=NS(status='member')),
             send_message=send, get_file=AsyncMock(side_effect=get_file))

    def sql(query, args=()):
        with connect() as db:
            return db.execute(query, args).fetchall()

    def item(message_id):
        return api.request('GET', '/api/telegram/fast-track?acquisition_version=1'
            f'&bot_id=123&telegram_chat_id=-123456&message_id={message_id}')['items'][0]

    def tick():
        with sqlite3.connect(voting.database) as db:
            db.execute('UPDATE source_intake SET retry_at=0 WHERE state="accepted"')
        with patch.dict(sys.modules, telegram_modules()):
            asyncio.run(voting.source_tick(bot, lambda: True))

    def submit(message_id, name, raw, caption):
        file_id = str(message_id)
        files[file_id] = raw
        message = NS(message_id=message_id, text=None, caption=caption, entities=[],
            caption_entities=[], edit_date=None, sender_chat=None, chat=NS(id=-123456),
            document=NS(file_name=name, file_id=file_id, file_size=len(raw)))
        update = NS(message=message, effective_message=message,
                    effective_user=NS(id=456, is_bot=False), callback_query=None)
        with patch.dict(sys.modules, telegram_modules()):
            asyncio.run(voting.source(update, NS(bot=bot)))
        return message, update

    def posts():
        with httpx.Client(timeout=30) as client:
            return publication.request(client, 'GET', '', params={
                'limit': 'all', 'formats': 'html,lexical', 'include': 'tags', 'order': 'id asc'})

    def source_hashes():
        result = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in sorted(Path('/app/newsletter').glob('*.py'))}
        result['plugin'] = hashlib.sha256(Path('/workspace/deployment/hermes-seha-voting/__init__.py').read_bytes()).hexdigest()
        for name in ('nginx.conf', '19-ghost-origin.envsh'):
            result[name] = hashlib.sha256((Path('/workspace/deployment') / name).read_bytes()).hexdigest()
        return result

    def fingerprint():
        def digest(value):
            raw = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
            return {'sha256': hashlib.sha256(raw).hexdigest(), 'rows': len(value)}
        tables = sql("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
        pg = {row['tablename']: digest(sql('SELECT to_jsonb(t) AS data FROM "' +
            row['tablename'] + '" t ORDER BY to_jsonb(t)::text')) for row in tables}
        def sqlite_tables(database):
            with sqlite3.connect('file:' + str(database) + '?mode=ro', uri=True) as db:
                return {name: digest(db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall())
                    for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")}
        sqlite = sqlite_tables(voting.database)
        legacy_sqlite = sqlite_tables('/home/epinews/pdf-plugin/seha-voting/messages.sqlite3') if LEGACY_STATE.exists() else {}
        remote = posts()
        with pymysql.connect(host='ghost-db', user='ghost', password='smoke-mysql', database='ghost') as db:
            with db.cursor() as cursor:
                cursor.execute('SHOW TABLES')
                mysql = {}
                for name, in cursor.fetchall():
                    cursor.execute('SELECT * FROM `' + name + '`')
                    mysql[name] = digest(sorted(cursor.fetchall(), key=lambda row: json.dumps(row, default=str)))
        media = {}
        for post in remote:
            if (post['feature_image'] or '').startswith('http://localhost:19080/content/images/'):
                path = urlsplit(post['feature_image']).path
                response = httpx.get('http://ui:8080' + path, timeout=30)
                response.raise_for_status()
                media[path] = hashlib.sha256(response.content).hexdigest()
        return {'postgres': pg, 'ghost_mysql': mysql, 'ghost_posts': digest(remote), 'ghost_media': media,
                'sqlite': sqlite, 'legacy_sqlite': legacy_sqlite}

    def check_fingerprint(expected):
        current = fingerprint()
        changes = {section: {key: {'before': expected[section].get(key), 'after': current[section].get(key)}
            for key in expected[section].keys() | current[section].keys()
            if expected[section].get(key) != current[section].get(key)}
            for section in expected.keys() | current.keys() if expected.get(section) != current.get(section)}
        assert not changes, json.dumps(changes, sort_keys=True)
        return current

    environment = {'GHOST_ADMIN_API_KEY': credentials['key'], 'GHOST_PUBLISHING_ENABLED': 'true',
        'GHOST_PUBLIC_URL': 'http://localhost:19080', 'EPINEWS_GHOST_ONLY': 'true',
        'EPINEWS_REQUIRE_APPROVAL': 'true'}
    with patch.dict(os.environ, environment):
        if mode != 'verify':
            saved = json.loads(STATE.read_text())
            assert source_hashes() == saved['source_sha256'], 'Tested backend/plugin source changed'
            current = check_fingerprint(saved['checkpoint'])
            if mode == 'persistence-check':
                before = fingerprint()
                for value in saved['published']:
                    assert not worker.process_one(value['job_id'], fast_track_only=True)
                    assert not publication.process_publication(value['story_id'])
                assert fingerprint() == before, 'Completed scoped replay changed durable state'
            print('PASS:', mode, f'exact {len(current["postgres"])} PG tables, '
                  f'{len(current["ghost_mysql"])} MySQL tables, {current["ghost_posts"]["rows"]} Ghost posts, {len(current["ghost_media"])} media, '
                  f'{len(current["sqlite"])} plugin SQLite tables'
                  + ('; completed replay unchanged' if mode == 'persistence-check' else ''), flush=True)
            return

        if STATE.exists():
            check_fingerprint(json.loads(STATE.read_text())['checkpoint'])
        elif LEGACY_STATE.exists():
            previous = json.loads(LEGACY_STATE.read_text())['checkpoint']
            initial = fingerprint()
            assert all(initial[key] == value for key, value in previous.items() if key != 'sqlite'), 'Prior staging data changed'
            assert initial['legacy_sqlite'] == previous['sqlite'], 'Prior plugin SQLite changed'
        # Allow resuming an interrupted check without deleting its evidence.
        allowed = {f'{base}/{name}' for base in (SOURCE, 'https://example.org/isolated-pdf')
                   for name in ('pdf', 'pdf-large', 'md', 'txt', 'model-failure', 'arabic-boundary', 'nonbmp-boundary')}
        assert all(row['article_url'] in allowed for row in sql('SELECT article_url FROM newsletter_jobs')), 'Unrelated queue present'
        resuming = bool(sql("SELECT id FROM newsletter_jobs WHERE article_url=%s",
                            (SOURCE + '/model-failure',)))
        published, original = [], None
        for message_id, suffix in ((1931, 'pdf'), (1902, 'md'), (1903, 'txt')):
            url = f'{SOURCE}/' + ('pdf-large' if suffix == 'pdf' else suffix)
            text = ('SYNTHETIC SMOKE SOURCE. Selectable report for isolated acceptance. ' * 5)
            if suffix == 'pdf':
                text = 'SYNTHETIC SMOKE SOURCE. ' + 'a\\' * 49975
            raw = pdf(text, 'Second selectable page.') if suffix == 'pdf' else (
                f'Source: {url}\nHeadline: Synthetic supplied report\n\n{text}').encode()
            message, update = submit(message_id, 'report.' + suffix, raw,
                                     '#source ' + url if suffix == 'pdf' else '#source')
            if suffix == 'pdf':
                original = message
                # Restart after reservation, before any download/extraction/API call.
                assert not calls and bot.get_file.await_count == 0
                voting = plugin.Voting(PLUGIN_HOME, 'http://localhost:19080', api, None, None)
            if not resuming:
                tick()
            current = item(message_id)
            job_id = current['job_id']
            saved = sql('SELECT * FROM newsletter_jobs WHERE id=%s', (job_id,))[0]
            assert text.rstrip() in saved['raw_content'] and saved['article_captured_at']
            if suffix == 'pdf':
                assert saved['raw_content'] == text.rstrip() + '\n\nSecond selectable page.'
                payload = {'bot_id': 123, 'telegram_chat_id': -123456, 'telegram_user_id': 456,
                           'message_id': message_id, 'url': url, 'source_text': saved['raw_content']}
                assert api.request('POST', '/api/telegram/fast-track?acquisition_version=1', payload)['job_id'] == job_id
                assert len(json.dumps(payload).encode()) > 128 * 1024
                print('PASS: real two-page PDF exact saved extraction; plugin JSON bytes:',
                      len(json.dumps(payload).encode()), flush=True)
            with patch.object(worker, 'render_page', side_effect=AssertionError('Supplied PDF/text fetched')):
                assert worker.process_one(job_id, fast_track_only=True) or saved['status'] == 'complete'
            current = item(message_id)
            assert publication.process_publication(current['story_id']) or current['status'] == 'published'
            current = item(message_id)
            assert current['status'] == 'published', current
            post = next(post for post in posts() if post['url'] == current['publication_url'])
            assert post['status'] == 'published' and url in post['html']
            assert all(part in post['html'] for part in BODY.split('\n\n'))
            public = httpx.get('http://ui:8080' + urlsplit(post['url']).path, timeout=30)
            assert public.status_code == 200 and BODY.split('\n\n')[0] in public.text
            if not resuming:
                tick()
                before = fingerprint()
                count, downloads = len(calls), bot.get_file.await_count
                with patch.dict(sys.modules, telegram_modules()):
                    asyncio.run(voting.source(update, NS(bot=bot)))
                voting = plugin.Voting(PLUGIN_HOME, 'http://localhost:19080', api, None, None)
                tick()
                assert len(calls) == count and bot.get_file.await_count == downloads
                assert fingerprint() == before, 'Duplicate message/plugin restart mutated state'
            published.append({'job_id': job_id, 'story_id': current['story_id']})
        print('PASS: PDF two-page extraction/reservation restart -> real API/saved text -> '
              'scoped worker -> three real public Ghost posts; md/txt regression; duplicate replay', flush=True)

        boundaries = []
        for message_id, suffix, text in ((1911, 'arabic-boundary', '\u0635' * 100000),
                                         (1912, 'nonbmp-boundary', '\U00010400' * 100000)):
            payload = {'bot_id': 123, 'telegram_chat_id': -123456, 'telegram_user_id': 456,
                       'message_id': message_id, 'url': f'{SOURCE}/{suffix}', 'source_text': text}
            size = len(json.dumps(payload).encode())
            assert size > 128 * 1024
            accepted = api.request('POST', '/api/telegram/fast-track?acquisition_version=1', payload)
            saved = sql('SELECT * FROM newsletter_jobs WHERE id=%s', (accepted['job_id'],))[0]
            assert saved['raw_content'] == text and saved['article_captured_at']
            assert saved['status'] == 'pending'
            assert not sql('SELECT id FROM newsletter_stories WHERE job_id=%s', (saved['id'],))
            assert item(message_id)['job_id'] == saved['id']
            boundaries.append({'message_id': message_id, 'job_id': saved['id'], 'json_bytes': size})
        print('PASS: 100000-character Arabic/non-BMP proxy receipts, exact raw_content, '
              'no worker/generation:', json.dumps(boundaries), flush=True)

        before = fingerprint()
        post_calls = sum(method == 'POST' for method, _, _ in calls)
        for message_id, raw in ((1904, b'%PDF-1.7\ninvalid'), (1905, pdf('')),
                (1906, pdf('Readable', encrypted=True)), (1907, pdf('Readable', '')),
                (1910, scanned_pdf())):
            submit(message_id, 'failure.pdf', raw, f'#source {SOURCE}/{message_id}')
            tick()
            with sqlite3.connect(voting.database) as db:
                assert db.execute('SELECT state FROM source_intake WHERE message=?',
                                  (message_id,)).fetchone()[0] == 'rejected'
        assert sum(method == 'POST' for method, _, _ in calls) == post_calls
        after = fingerprint()
        assert after['postgres'] == before['postgres'] and after['ghost_posts'] == before['ghost_posts']
        assert after['ghost_media'] == before['ghost_media']
        print('PASS: malformed, scanned/empty, encrypted, mixed selectable/scanned PDFs: '
              'rejected locally, zero backend POST/jobs/generation/publication', flush=True)

        # A readable PDF whose synthetic model fails must not publish.
        submit(1908, 'model-failure.pdf', pdf('Synthetic model failure report. ' * 10),
               '#source ' + SOURCE + '/model-failure')
        tick()
        failed = item(1908)
        httpx.post('http://fixture:8090/control', json={'fail': True}).raise_for_status()
        try:
            if not resuming:
                assert worker.process_one(failed['job_id'], fast_track_only=True)
        finally:
            httpx.post('http://fixture:8090/control', json={'fail': False}).raise_for_status()
        assert sql('SELECT status FROM newsletter_jobs WHERE id=%s', (failed['job_id'],))[0]['status'] == 'failed'
        assert not sql('SELECT id FROM newsletter_stories WHERE job_id=%s', (failed['job_id'],))
        assert fingerprint()['ghost_posts'] == before['ghost_posts']
        print('PASS: synthetic model transport failure leaves failed job and no Ghost post', flush=True)

        files['reply-image'] = PNG
        image = NS(message_id=1909, text=None, caption=None, edit_date=None, sender_chat=None,
            chat=NS(id=-123456), reply_to_message=original, document=None,
            photo=[NS(file_id='reply-image', file_size=len(PNG))])
        update = NS(message=image, effective_message=image, effective_user=NS(id=456, is_bot=False), callback_query=None)
        with patch.dict(sys.modules, telegram_modules()):
            asyncio.run(voting.image(update, NS(bot=bot)))
            asyncio.run(voting.image_tick(bot, lambda: True))
            asyncio.run(voting.source_deliver(bot, lambda: True))
        with sqlite3.connect(voting.database) as db:
            assert db.execute('SELECT state FROM image_intake WHERE message=1909').fetchone()[0] == 'done'
        story_id = published[0]['story_id']
        for _ in range(5):
            publication.process_published_image(story_id)
            post = next(post for post in posts() if post['url'] == item(1931)['publication_url'])
            if post['feature_image']:
                break
            time.sleep(1.1)
        assert post['feature_image'], 'Saved reply image not attached'
        response = httpx.get('http://ui:8080' + urlsplit(post['feature_image']).path, timeout=30)
        assert response.status_code == 200 and response.content == PNG
        assert sql('SELECT image_policy FROM newsletter_jobs WHERE id=%s',
                   (published[0]['job_id'],))[0]['image_policy'] == 'telegram-upload-v1'
        assert not sql('SELECT id FROM newsletter_sources') and not sql('SELECT id FROM newsletter_assessments')
        fixture_health = httpx.get('http://fixture:8090/health').json()
        assert fixture_health['image_requests'] == 0
        if LEGACY_STATE.exists():
            assert fingerprint()['legacy_sqlite'] == json.loads(LEGACY_STATE.read_text())['checkpoint']['sqlite']
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        state.update(published=published, boundaries=boundaries, checkpoint=fingerprint(),
                     source_sha256=source_hashes(), fixture_health=fixture_health)
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
        print('PASS: reply to original PDF -> real image receipt -> scoped Ghost image upload/association; '
              'identical public PNG, zero image provider calls; fingerprint checkpoint saved', flush=True)


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) == 2 else ''
    assert mode in ('fixture', 'verify', 'persistence-save', 'persistence-check')
    if mode == 'fixture':
        from check_fast_track_real import fixture
        fixture()
    else:
        acceptance(mode)
