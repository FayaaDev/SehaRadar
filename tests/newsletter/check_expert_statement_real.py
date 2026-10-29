"""Synthetic real Ghost/SQL acceptance. Run in fresh epinews-smoke only, worker held.

Mount tests at /workspace/tests/newsletter, deployment at /workspace/deployment;
PYTHONPATH=/app:/workspace/tests/newsletter. Modes: verify, persistence-save,
persistence-check. Retain /home/epinews/expert-statement-real.json and its key cache.
Only the HTTP transport fault cases are intercepted; Ghost and SQL remain real.
"""
import hashlib
import json
import os
import secrets
import struct
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from urllib.parse import urlsplit

import httpx
from fastapi.testclient import TestClient

import check_telegram_feedback_real as h
from check_draft_actions_real import sql_snapshot
from newsletter import draft_actions, publication
from newsletter.db import connect
from newsletter.services import ServiceError

STATE = Path('/home/epinews/' + os.environ.get('EXPERT_CHECK_STATE', 'expert-statement-real.json'))
STATEMENT = 'SYNTHETIC ONLY: <script> & "quoted"\nSecond line — no medical advice.'
PASSWORD_FILE = Path('/home/epinews/expert-owner-password')


def synthetic_png():
    # Real dimensions exercise Ghost srcset; a 1px image rounds naturalWidth to 0.
    def chunk(kind, data):
        return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))
    rows = b''.join(b'\x00' + (b'\x22\xba\xde' if y < 400 else b'\xe9\xef\xf4') * 1200
                    for y in range(800))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!2I5B', 1200, 800, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def get(owner, state, name):
    return h.native(owner, state, 'GET', '/ghost/api/admin/posts/' +
                    state['fixtures'][name]['id'] + '/?formats=lexical,html')['posts'][0]


def create(owner, state, name):
    post = h.native(owner, state, 'POST', '/ghost/api/admin/posts/?source=html', 201,
        json={'posts': [{'title': 'SYNTHETIC expert statement ' + name,
                         'slug': 'synthetic-expert-' + name + '-' + uuid4().hex[:8],
                         'status': 'draft', 'html': '<p>Initial immutable draft.</p>'}]})['posts'][0]
    with connect() as db:
        story = h.AssessmentSchemaTests.story(None, db)
        db.execute('''INSERT INTO newsletter_publications
            (story_id,integration_id,ghost_id,ghost_status,status,delivered_at)
            VALUES (%s,%s,%s,'draft','published',now())''', (story['id'], uuid4(), post['id']))
    state.setdefault('fixtures', {})[name] = {'id': post['id'], 'story_id': story['id']}
    h.save(state)
    h.native(owner, state, 'PUT', f'/ghost/api/admin/posts/{post["id"]}/?source=html',
        json={'posts': [{'updated_at': post['updated_at'],
            'html': '<p><strong>SYNTHETIC human edit.</strong> Saved after delivery.</p>'
                    '<p>Second paragraph with <em>formatting</em> and a '
                    '<a href="https://example.invalid/source">citation</a>.</p>',
            'custom_excerpt': 'Editor excerpt retained', 'feature_image': state['image'],
            'feature_image_alt': 'Synthetic image', 'tags': [{'name': 'synthetic-expert'}]}]})
    return get(owner, state, name)


def endpoint(state, name):
    return h.route(state, name)


def submit(bot, state, name, body, code=200):
    return h.checked(bot.post(endpoint(state, name), json=body), code)


def snapshot(owner, state):
    posts = {name: get(owner, state, name) for name in state['fixtures']}
    normalize_posts(posts)
    media = {}
    for post in posts.values():
        path = urlsplit(post['feature_image']).path
        response = owner.get(path)
        assert response.status_code == 200
        media[path] = hashlib.sha256(response.content).hexdigest()
    return {'posts': posts, 'sql': sql_snapshot(state), 'media': media}


def normalize_posts(posts):
    for post in posts.values():
        for author in [*post['authors'], post['primary_author']]:
            author.pop('last_seen', None)
            author.pop('updated_at', None)
        # Ghost startup touches the default paid tier clock, not article content.
        for tier in post.get('tiers', []):
            tier.pop('updated_at', None)


def verify(owner, bot, state):
    assert not state.get('fixtures'), 'Use persistence modes for an existing run'
    image = owner.post('/ghost/api/admin/images/upload/', files={'file': ('synthetic.png', synthetic_png(), 'image/png')})
    assert image.status_code == 201
    state['image'] = image.json()['images'][0]['url']
    state['callbacks'] = {}
    real = publication.request
    for name in ('success', 'duplicate', 'race', 'lost-response', 'revision-conflict', 'existing-card'):
        before = create(owner, state, name)
        body = {**h.payload(), 'statement': STATEMENT, 'statement_message_id': 7654321}
        state['callbacks'][name] = body
        h.save(state)
        writes = []

        def transport(client, method, path, **kwargs):
            if method == 'PUT':
                changes = kwargs['json']['posts'][0]
                assert changes['status'] == 'published' and 'lexical' in changes
                assert changes['updated_at'] == before['updated_at']
                with connect() as db:
                    row = db.execute('SELECT * FROM newsletter_draft_actions WHERE ghost_post_id=%s',
                                     (before['id'],)).fetchone()
                    assert row['statement'] == STATEMENT and row['statement_message_id'] == 7654321
                writes.append(changes)
                if name == 'revision-conflict':
                    # Ghost's revision comparison has whole-second precision.
                    time.sleep(1.1)
                    h.native(owner, state, 'PUT', f'/ghost/api/admin/posts/{before["id"]}/',
                        json={'posts': [{'updated_at': before['updated_at'], 'custom_excerpt': 'Concurrent editor wins'}]})
                result = real(client, method, path, **kwargs)
                if name == 'lost-response':
                    raise ServiceError('Synthetic lost acknowledgement after actual Ghost write')
                return result
            return real(client, method, path, **kwargs)

        if name == 'existing-card':
            h.native(owner, state, 'PUT', f'/ghost/api/admin/posts/{before["id"]}/',
                json={'posts': [{'updated_at': before['updated_at'],
                    'lexical': draft_actions.statement_document(before, 'Existing editor card')} ]})
            unchanged = snapshot(owner, state)
            submit(bot, state, name, body, 409)
            assert snapshot(owner, state) == unchanged
            print('PASS real Ghost: existing-card rejected without mutation', flush=True)
            continue
        with patch.object(publication, 'request', side_effect=transport):
            if name in ('duplicate', 'race'):
                other = body if name == 'duplicate' else {**body, 'callback_id': uuid4().hex}
                with ThreadPoolExecutor(2) as pool:
                    responses = list(pool.map(lambda payload: bot.post(endpoint(state, name), json=payload),
                                              (body, other)))
                # Either competing callback can win; replay the accepted identity.
                if name == 'race':
                    assert sorted(r.status_code for r in responses) == [200, 409]
                else:
                    assert [r.status_code for r in responses] == [200, 200]
                    assert sorted(r.json()['replayed'] for r in responses) == [False, True]
                result = next(r.json() for r in responses if r.status_code == 200)
                if name == 'race' and responses[1].status_code == 200:
                    body = other
                    state['callbacks'][name] = body
            else:
                result = submit(bot, state, name, body)
        assert len(writes) == 1, (name, 'not exactly one publish PUT')
        after = get(owner, state, name)
        if name == 'revision-conflict':
            assert result['action']['status'] == 'failed'
            assert after['status'] == 'draft' and after['lexical'] == before['lexical']
            assert after['custom_excerpt'] == 'Concurrent editor wins'
        else:
            assert after['status'] == 'published'
            assert draft_actions.statement_confirmed(after, STATEMENT)
            document = json.loads(after['lexical'])
            assert document['root']['children'][1:] == json.loads(before['lexical'])['root']['children']
            assert after['html'].endswith(before['html'])
            for field in ('title', 'slug', 'custom_excerpt', 'feature_image', 'feature_image_alt', 'tags'):
                assert after[field] == before[field], (name, field)
            assert result['action']['status'] == ('uncertain' if name == 'lost-response' else 'published')
        with patch.object(publication, 'request', side_effect=lambda client, method, path, **kw:
                real(client, method, path, **kw) if method == 'GET' else
                (_ for _ in ()).throw(AssertionError('Replay attempted a write'))):
            replay = submit(bot, state, name, body)
            assert replay['replayed']
            assert replay['action']['status'] == ('failed' if name == 'revision-conflict' else 'published')
            submit(bot, state, name, {**body, 'statement': 'Changed text'}, 409)
        assert get(owner, state, name) == after
        print('PASS real Ghost:', name, flush=True)
    state['verified'] = True
    h.save(state)


def main():
    h.guard()
    os.umask(0o077)
    mode = sys.argv[1] if len(sys.argv) == 2 else 'verify'
    assert mode in ('verify', 'persistence-save', 'persistence-check')
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if not PASSWORD_FILE.exists():
        PASSWORD_FILE.write_text(secrets.token_urlsafe(36))
    password = PASSWORD_FILE.read_text()
    with patch.object(h, 'STATE', STATE), httpx.Client(base_url=h.BASE,
            headers={'Origin': h.ORIGIN}, timeout=60) as owner:
        setup = h.native(owner, state, 'GET', '/ghost/api/admin/authentication/setup/')
        if not setup['setup'][0]['status']:
            assert mode == 'verify'
            h.native(owner, state, 'POST', '/ghost/api/admin/authentication/setup/', 201,
                json={'setup': [{'name': 'Synthetic owner', 'email': 'owner@example.test',
                                 'password': password, 'blogTitle': 'SehaRadar synthetic staging'}]})
        h.native(owner, state, 'POST', '/ghost/api/admin/session/', 201,
                 json={'username': 'owner@example.test', 'password': password})
        key = h.integration_key(owner, state)
        if mode == 'verify':
            h.native(owner, state, 'PUT', '/ghost/api/admin/themes/edition-epinews-ea97608/activate/')
            integrations = h.native(owner, state, 'GET', '/ghost/api/admin/integrations/?limit=all')['integrations']
            integration = next(i for i in integrations if i['name'] == h.INTEGRATION)
            integration = h.native(owner, state, 'GET',
                f'/ghost/api/admin/integrations/{integration["id"]}/?include=api_keys')['integrations'][0]
            content = next(k['secret'] for k in integration['api_keys'] if k['type'] == 'content')
            Path('/home/epinews/expert-reader.env').write_text('GHOST_CONTENT_API_KEY=' + content + '\n')
        with patch.dict(os.environ, {'GHOST_API_URL': 'http://ghost:2368', 'GHOST_PUBLIC_URL': h.ORIGIN,
                'GHOST_ADMIN_API_KEY': key, 'EPINEWS_REQUIRE_AUTH': 'true',
                'EPINEWS_TELEGRAM_FEEDBACK_TOKEN': h.TOKEN, 'EPINEWS_TELEGRAM_CHAT_ID': str(h.CHAT)}):
            bot = TestClient(h.app_module.app, headers={'Authorization': 'Bearer ' + h.TOKEN})
            try:
                if mode == 'verify':
                    verify(owner, bot, state)
                else:
                    assert state.get('verified')
                    current = snapshot(owner, state)
                    if mode == 'persistence-save':
                        state['checkpoint'] = current
                        h.save(state)
                    else:
                        normalize_posts(state['checkpoint']['posts'])
                        if current != state['checkpoint']:
                            for section, values in current.items():
                                for name, value in values.items():
                                    old = state['checkpoint'][section][name]
                                    if value != old:
                                        print('CHANGED', section, name,
                                            [k for k in value if value[k] != old.get(k)]
                                            if isinstance(value, dict) else 'rows')
                        assert current == state['checkpoint'], 'Ghost/SQL changed across recreation'
                        with patch.object(publication, 'request', side_effect=AssertionError('Settled replay attempted Ghost HTTP')):
                            for name, body in state['callbacks'].items():
                                if name == 'existing-card':
                                    continue
                                result = submit(bot, state, name, body)
                                assert result['replayed']
                                assert result['action']['status'] == ('failed' if name == 'revision-conflict' else 'published')
                        assert snapshot(owner, state) == current, 'Post-recreation replay changed content or evidence'
                    print('PASS:', mode, 'Ghost posts, image bytes and six SQL tables/current feedback')
            finally:
                bot.close()
        print('PUBLIC_FIXTURE', get(owner, state, 'success')['url'])


if __name__ == '__main__':
    main()
