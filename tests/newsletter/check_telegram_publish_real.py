"""Real Telegram publication with current timestamp; retained epinews-smoke ONLY.

Mount backend at /app/newsletter and tests at /workspace/tests/newsletter;
PYTHONPATH=/app:/workspace/tests/newsletter. Keep worker held. Modes: verify,
persistence-save, persistence-check (after actual service recreation). Separate
state retains two delivered synthetic identities; never reset publication barriers.
"""

import json
import os
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

import check_telegram_feedback_real as helper
from newsletter import publication
from newsletter.db import connect


STATE = Path('/home/epinews/telegram-publish-smoke.json')
TITLE = 'SYNTHETIC Telegram publish verification — ليس خبراً حقيقياً'
KINDS = {'published': 'posts', 'unpublish': 'posts', 'unmanaged': 'posts',
         'page': 'pages', 'scheduled': 'posts'}


def post(owner, state, name):
    kind = KINDS[name]
    return helper.native(owner, state, 'GET',
        f'/ghost/api/admin/{kind}/{state["fixtures"][name]["id"]}/?formats=lexical,html')[kind][0]


def snapshots(owner, state):
    return {name: post(owner, state, name) for name in KINDS}


def fixtures(owner, state):
    assert not state.get('verified'), 'Already verified; use persistence modes, never reset barriers'
    for name, kind in KINDS.items():
        if name in state.get('fixtures', {}):
            fixture = state['fixtures'][name]
            value = post(owner, state, name)
            assert value['title'] == TITLE
            assert value['status'] == ('scheduled' if name == 'scheduled' else 'draft'), 'Never reset published fixtures'
            with connect() as db:
                mapping = db.execute('SELECT story_id FROM newsletter_publications WHERE ghost_id=%s',
                                     (fixture['id'],)).fetchone()
                assert mapping == ({'story_id': fixture['story_id']} if name != 'unmanaged' else None)
            continue
        value = helper.native(owner, state, 'POST', f'/ghost/api/admin/{kind}/?source=html', 201,
            json={kind: [{'title': TITLE, 'status': 'draft',
                         'html': '<p>نص اصطناعي محفوظ للتحقق من النشر فقط.</p><p>Second paragraph.</p>',
                         'tags': [{'name': 'synthetic-telegram-publish'}]}]})[kind][0]
        fixture = state.setdefault('fixtures', {})[name] = {'id': value['id']}
        helper.save(state)
        if name != 'unmanaged':
            with connect() as db:
                story = helper.AssessmentSchemaTests.story(None, db)
                db.execute('UPDATE newsletter_stories SET headline=%s WHERE id=%s', (TITLE, story['id']))
                # Delivered mapping only; no enqueue, processing, or activation.
                db.execute("""INSERT INTO newsletter_publications
                    (story_id,integration_id,ghost_id,ghost_status,status,delivered_at)
                    VALUES (%s,%s,%s,'draft','published',now())""",
                    (story['id'], uuid4(), value['id']))
                fixture['story_id'] = story['id']
            helper.save(state)
        if name == 'scheduled':
            helper.native(owner, state, 'PUT', f'/ghost/api/admin/posts/{value["id"]}/',
                json={'posts': [{'updated_at': value['updated_at'], 'status': 'scheduled',
                                'published_at': (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()}]})


def payload():
    body = helper.payload()
    del body['label']
    return body


def publish(bot, state, name, body, code=200):
    return helper.checked(bot.post(f'/api/telegram/posts/{state["fixtures"][name]["id"]}/publish',
                                   json=body), code)


@contextmanager
def no_put():
    real = httpx.HTTPTransport.handle_request

    def guarded(transport, request):
        assert request.method == 'GET', 'Reconciliation/refusal attempted a Ghost write'
        return real(transport, request)

    with patch.object(httpx.HTTPTransport, 'handle_request', guarded):
        yield


def editorial(value):
    return {key: value[key] for key in ('title', 'lexical', 'html', 'tags', 'authors',
        'primary_author', 'slug', 'custom_excerpt', 'feature_image', 'featured', 'visibility',
        'codeinjection_head', 'codeinjection_foot', 'canonical_url')}


def sql_snapshot(state):
    ids = [fixture['id'] for fixture in state['fixtures'].values()]
    with connect() as db:
        return {table: db.execute(f'SELECT to_jsonb(t) AS data FROM {table} t '
                                 f'WHERE {column}=ANY(%s) ORDER BY {column}', (ids,)).fetchall()
                for table, column in (('newsletter_telegram_publications', 'ghost_post_id'),
                                      ('newsletter_publications', 'ghost_id'))}


def anonymous(owner, state, name):
    value = post(owner, state, name)
    assert value['status'] == 'published'
    url = urlsplit(value['url'])
    assert (url.scheme, url.netloc) == ('http', 'localhost:19080')
    with httpx.Client(base_url=helper.BASE, timeout=30) as client:
        response = client.get(url.path)
        assert response.status_code == 200, ('anonymous article', response.status_code)
        assert TITLE in response.text


def verify(owner, bot, state):
    with connect() as db:
        assert db.execute("SELECT to_regclass('newsletter_telegram_publications') AS table_name").fetchone()['table_name'], \
            'Smoke schema migration required: newsletter_telegram_publications is missing; no startup/activation run by this check'
    fixtures(owner, state)
    state['callbacks'] = {name: payload() for name in ('published', 'unpublish')}
    helper.save(state)
    before = snapshots(owner, state)
    listed = helper.checked(bot.get('/api/telegram/drafts?limit=20'))['drafts']
    assert {state['fixtures'][n]['id'] for n in state['callbacks']} <= {p['ghost_post_id'] for p in listed}
    mapping_before = sql_snapshot(state)['newsletter_publications']
    assert sql_snapshot(state)['newsletter_telegram_publications'] == []
    real = publication.request
    writes = []

    def publication_put(client, method, path, **kwargs):
        if method == 'PUT':
            expected = next(n for n in state['callbacks'] if path == state['fixtures'][n]['id'] + '/')
            published_at = kwargs['json']['posts'][0]['published_at']
            timestamp = datetime.fromisoformat(published_at.replace('Z', '+00:00'))
            assert timestamp.utcoffset() == timedelta(0)
            assert publication_started <= timestamp <= datetime.now(timezone.utc)
            assert kwargs == {'params': {'save_revision': 'true'}, 'json': {'posts': [{
                'updated_at': before[expected]['updated_at'], 'status': 'published',
                'published_at': published_at}]}}
            writes.append(expected)
        else:
            assert method == 'GET'
        return real(client, method, path, **kwargs)

    state['results'] = {}
    with patch.object(publication, 'request', side_effect=publication_put):
        for name, body in state['callbacks'].items():
            publication_started = datetime.now(timezone.utc)
            result = publish(bot, state, name, body)
            assert result == {'ghost_post_id': state['fixtures'][name]['id'], 'status': 'published',
                              'url': post(owner, state, name)['url']}
            state['results'][name] = result
            helper.save(state)
    assert writes == ['published', 'unpublish'], 'Expected exactly one publication PUT per fresh draft'
    after = snapshots(owner, state)
    for name in state['callbacks']:
        assert after[name]['status'] == 'published'
        assert before[name]['lexical'] and before[name]['html'] and before[name]['tags'] and before[name]['authors']
        assert editorial(after[name]) == editorial(before[name]), 'Publication changed native editorial content'
        anonymous(owner, state, name)
    for name in ('unmanaged', 'page', 'scheduled'):
        assert after[name] == before[name]
    listed = helper.checked(bot.get('/api/telegram/drafts?limit=20'))['drafts']
    assert not {state['fixtures'][n]['id'] for n in state['callbacks']} & {p['ghost_post_id'] for p in listed}

    saved = sql_snapshot(state)
    assert saved['newsletter_publications'] == mapping_before, 'Endpoint changed delivered mappings'
    assert len(saved['newsletter_telegram_publications']) == 2
    for row in saved['newsletter_telegram_publications']:
        event = row['data']
        name = next(n for n in state['callbacks'] if state['fixtures'][n]['id'] == event['ghost_post_id'])
        body = state['callbacks'][name]
        assert all(event[key] == body[key] for key in body)
        assert event['result'] == state['results'][name] and event['created_at']
    with no_put():
        for name, body in state['callbacks'].items():
            assert publish(bot, state, name, body) == state['results'][name]
            assert publish(bot, state, name, payload()) == state['results'][name]
        for name, code in (('unmanaged', 404), ('page', 404), ('scheduled', 409)):
            publish(bot, state, name, payload(), code)
    assert snapshots(owner, state) == after
    assert sql_snapshot(state) == saved, 'Replay/refusal changed durable publication rows'

    current = post(owner, state, 'unpublish')
    assert current['title'] == TITLE
    helper.native(owner, state, 'PUT', f'/ghost/api/admin/posts/{current["id"]}/',
                  json={'posts': [{'updated_at': current['updated_at'], 'status': 'draft'}]})
    unpublished = snapshots(owner, state)
    assert unpublished['unpublish']['status'] == 'draft'
    with no_put():
        publish(bot, state, 'unpublish', state['callbacks']['unpublish'], 409)
        publish(bot, state, 'unpublish', payload(), 409)
    assert snapshots(owner, state) == unpublished, 'Old callback republished manually unpublished draft'
    assert sql_snapshot(state) == saved, 'Manual unpublish lost/changed the durable write barrier'
    state['verified'] = True
    helper.save(state)
    print('PASS: real publication PUTs with current UTC timestamps; lexical/title/tags/authors/content preserved; anonymous 200; '
          'draft-list removal; same/new callbacks without PUT; manual-unpublish barrier; unmanaged/page/scheduled refusal')


def persistence(owner, bot, state, mode):
    assert state.get('verified'), 'Run verify before persistence modes'
    posts = snapshots(owner, state)
    assert posts['published']['status'] == 'published'
    assert posts['unpublish']['status'] == 'draft'
    assert posts['scheduled']['status'] == 'scheduled'
    sql = sql_snapshot(state)
    assert len(sql['newsletter_telegram_publications']) == 2
    with no_put():
        assert publish(bot, state, 'published', state['callbacks']['published']) == state['results']['published']
        assert publish(bot, state, 'published', payload()) == state['results']['published']
        publish(bot, state, 'unpublish', state['callbacks']['unpublish'], 409)
        publish(bot, state, 'unpublish', payload(), 409)
    assert sql_snapshot(state) == sql
    assert snapshots(owner, state) == posts
    anonymous(owner, state, 'published')
    # Native login changes author activity clocks, not editorial/post state.
    for value in posts.values():
        for author in [*value['authors'], value['primary_author']]:
            author.pop('last_seen', None)
            author.pop('updated_at', None)
    current = {'sql': sql, 'posts': posts}
    if mode == 'persistence-save':
        state['checkpoint'] = current
        helper.save(state)
    else:
        assert current == state['checkpoint'], 'Publication rows or native posts changed across recreation'
    print('PASS:', mode, 'publication rows, full native posts/status, anonymous 200 and durable no-PUT replay/barrier')


def main():
    helper.guard()
    os.umask(0o077)
    mode = sys.argv[1] if len(sys.argv) == 2 else 'verify'
    assert len(sys.argv) <= 2 and mode in ('verify', 'persistence-save', 'persistence-check')
    assert helper.KEY_FILE.exists(), 'Run feedback helper first; reuse current dedicated cached integration key'
    original_path = helper.STATE
    original = original_path.read_bytes() if original_path.exists() else None
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    try:
        with patch.object(helper, 'STATE', STATE), httpx.Client(
                base_url=helper.BASE, headers={'Origin': helper.ORIGIN}, timeout=30) as owner:
            helper.native(owner, state, 'POST', '/ghost/api/admin/session/', 201,
                json={'username': 'owner@example.test', 'password': 'GhostSmoke-LocalOnly-20261012!'})
            key = helper.integration_key(owner, state)
            with patch.dict(os.environ, {'EPINEWS_TELEGRAM_FEEDBACK_TOKEN': helper.TOKEN,
                    'EPINEWS_TELEGRAM_CHAT_ID': str(helper.CHAT), 'GHOST_API_URL': 'http://ghost:2368',
                    'GHOST_PUBLIC_URL': helper.ORIGIN, 'GHOST_ADMIN_API_KEY': key,
                    'EPINEWS_REQUIRE_AUTH': 'true'}):
                # No lifespan/startup: no schema activation or unrelated queue processing.
                bot = TestClient(helper.app_module.app, headers={'Authorization': 'Bearer ' + helper.TOKEN})
                try:
                    if mode == 'verify':
                        verify(owner, bot, state)
                    else:
                        persistence(owner, bot, state, mode)
                finally:
                    bot.close()
    finally:
        assert (original_path.read_bytes() if original_path.exists() else None) == original, 'Feedback fixture state changed'


if __name__ == '__main__':
    main()
