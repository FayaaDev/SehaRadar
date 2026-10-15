"""Real Ghost/PostgreSQL Telegram contract; ONLY retained epinews-smoke.

Run with PYTHONPATH=/app:/workspace/tests/newsletter. Modes: verify (default),
persistence-save, persistence-check. Keep worker stopped throughout. Fixture IDs,
credential-safe native response records and persistence checkpoint live in
/home/epinews/telegram-feedback-smoke.json. No provider/outbox processing.
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

import newsletter.app as app_module
from newsletter import assessment, publication
from newsletter.db import connect
from newsletter.feedback import SEMANTICS_VERSION, current_feedback
from test_assessment_schema import AssessmentSchemaTests


BASE = 'http://ui:8080'
ORIGIN = 'http://localhost:19080'
TOKEN = 'smoke-telegram-voting'
CHAT = -5042654924
TITLE = 'SYNTHETIC Telegram vote verification — ليس خبراً حقيقياً'
STATE = Path('/home/epinews/telegram-feedback-smoke.json')
KEY_FILE = Path('/home/epinews/telegram-feedback-ghost-key.json')
INTEGRATION = 'Telegram voting smoke'
KINDS = {'managed': 'posts', 'unmanaged': 'posts', 'page': 'pages',
         'published': 'posts', 'scheduled': 'posts'}


def guard():
    if sys.flags.optimize:
        raise RuntimeError('Assertions must be enabled')
    assert os.environ['DATABASE_URL'] == 'postgresql://epinews:smoke-postgres@database:5432/epinews'
    assert os.environ['APP_TOKEN'] == 'smoke-token'
    assert not os.environ.get('PGOPTIONS', '').strip(), 'Use main smoke database, no search_path override'


def save(state):
    temporary = STATE.with_suffix('.tmp')
    with temporary.open('w') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2))
    temporary.replace(STATE)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def native(owner, state, method, path, expected=200, **kwargs):
    response = owner.request(method, path, **kwargs)
    # Never record headers, cookies, credentials, response bodies or exception text.
    state.setdefault('native_responses', []).append({
        'method': method, 'path': path, 'status': response.status_code})
    state['native_responses'] = state['native_responses'][-200:]
    save(state)
    assert response.status_code == expected, (method, path, response.status_code, expected)
    return response.json() if response.content and 'application/json' in response.headers.get('content-type', '') else None


def integration_key(owner, state):
    if KEY_FILE.exists():
        KEY_FILE.chmod(0o600)
        cached = json.loads(KEY_FILE.read_text())
        assert cached.get('name') == INTEGRATION, 'Refuse unrelated integration cache'
        key = cached['key']
    else:
        integrations = native(owner, state, 'GET', '/ghost/api/admin/integrations/?limit=all')['integrations']
        matches = [item for item in integrations if item['name'] == INTEGRATION]
        assert len(matches) <= 1, 'Ambiguous dedicated smoke integration'
        if matches:
            integration = matches[0]
            if not integration.get('api_keys'):
                integration = native(owner, state, 'GET',
                    f'/ghost/api/admin/integrations/{integration["id"]}/?include=api_keys')['integrations'][0]
        else:
            integration = native(owner, state, 'POST', '/ghost/api/admin/integrations/', 201,
                                 json={'integrations': [{'name': INTEGRATION}]})['integrations'][0]
        assert integration['name'] == INTEGRATION
        keys = [item for item in integration.get('api_keys', []) if item['type'] == 'admin']
        assert len(keys) == 1, 'Dedicated integration admin key unavailable; no existing integration modified'
        key = keys[0]['secret']
        cached = {'name': INTEGRATION, 'integration_id': integration['id'], 'key': key}
        temporary = KEY_FILE.with_suffix('.tmp')
        with temporary.open('w') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(json.dumps(cached))
        temporary.replace(KEY_FILE)
    assert isinstance(key, str) and ':' in key, 'Invalid dedicated integration cache'
    return key


def post(owner, state, name):
    kind = KINDS[name]
    return native(owner, state, 'GET',
                  f'/ghost/api/admin/{kind}/{state["fixtures"][name]["id"]}/?formats=lexical,html')


def snapshots(owner, state):
    # Full native JSON, including lexical/html, tags, authors and updated_at.
    return {name: post(owner, state, name) for name in KINDS}


def transition(owner, state, name, status):
    current = post(owner, state, name)[KINDS[name]][0]
    assert current['title'] == TITLE, 'Refuse to modify non-synthetic content'
    if current['status'] == status:
        return
    payload = {'updated_at': current['updated_at'], 'status': status}
    if status == 'scheduled':
        payload['published_at'] = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    native(owner, state, 'PUT', f'/ghost/api/admin/{KINDS[name]}/{current["id"]}/',
           json={KINDS[name]: [payload]})
    assert post(owner, state, name)[KINDS[name]][0]['status'] == status


def fixtures(owner, state):
    for name, kind in KINDS.items():
        if name not in state.setdefault('fixtures', {}):
            created = native(owner, state, 'POST', f'/ghost/api/admin/{kind}/?source=html', 201,
                             json={kind: [{'title': TITLE, 'status': 'draft',
                                           'html': '<p>نص اصطناعي للتحقق من التصويت فقط.</p>'}]})
            state['fixtures'][name] = {'id': created[kind][0]['id']}
            save(state)
        value = post(owner, state, name)[kind][0]
        assert value['title'] == TITLE
        fixture = state['fixtures'][name]
        with connect() as db:
            mapping = db.execute('SELECT story_id FROM newsletter_publications WHERE ghost_id=%s',
                                 (fixture['id'],)).fetchone()
            if name == 'unmanaged':
                assert mapping is None
                continue
            if mapping is None:
                assert 'story_id' not in fixture, 'Retained fixture mapping lost; do not silently replace'
                story = AssessmentSchemaTests.story(None, db)
                db.execute('UPDATE newsletter_stories SET headline=%s WHERE id=%s', (TITLE, story['id']))
                # A delivered identity only: no pending delivery/outbox claim is created.
                db.execute("""INSERT INTO newsletter_publications
                    (story_id,integration_id,ghost_id,ghost_status,status,delivered_at)
                    VALUES (%s,%s,%s,'draft','published',now())""",
                           (story['id'], uuid4(), fixture['id']))
                mapping = {'story_id': story['id']}
            if 'story_id' in fixture:
                assert fixture['story_id'] == mapping['story_id']
            fixture['story_id'] = mapping['story_id']
        save(state)
    transition(owner, state, 'managed', 'draft')
    transition(owner, state, 'published', 'draft')
    transition(owner, state, 'scheduled', 'scheduled')


def route(state, name='managed'):
    return f'/api/telegram/posts/{state["fixtures"][name]["id"]}/feedback'


def bridge(state):
    return f'/ghost/epinews-feedback/{state["fixtures"]["managed"]["id"]}/'


def payload(label='like'):
    return {'label': label, 'telegram_user_id': 912345678, 'telegram_chat_id': CHAT,
            'message_id': 123456789, 'callback_id': 'real-smoke-' + uuid4().hex}


def checked(response, code=200):
    assert response.status_code == code, ('backend status', response.status_code, code)
    if code == 200:
        assert response.headers['cache-control'] == 'private, no-store'
        return response.json()


def vote(bot, state, body, name='managed'):
    result = checked(bot.post(route(state, name), json=body))
    assert set(result) == {'feedback', 'event_id', 'replayed'}
    return result


def sql_snapshot(state):
    ids = [v['story_id'] for v in state['fixtures'].values() if 'story_id' in v]
    with connect() as db:
        return {table: db.execute(f'SELECT to_jsonb(t) AS data FROM {table} t '
                                 'WHERE story_id=ANY(%s) ORDER BY id', (ids,)).fetchall()
                for table in ('newsletter_assessments', 'newsletter_feedback_events')}


def examples(state):
    with connect() as db:
        cutoff = db.execute('SELECT clock_timestamp() AS t').fetchone()['t']
        return [e for e in assessment.preference_examples(
            db, cutoff=cutoff, semantics_version=SEMANTICS_VERSION)['examples']
                if e['story_id'] == state['fixtures']['managed']['story_id']]


def auth(owner, bot, state):
    cookie = '; '.join(f'{k}={v}' for k, v in owner.cookies.items())
    for method, path in [('GET', '/api/telegram/drafts'), ('GET', route(state)), ('POST', route(state))]:
        for headers in ({'Authorization': ''}, {'Authorization': 'Bearer smoke-token'},
                        {'Authorization': 'Bearer wrong'}, {'Cookie': 'ghost-admin-api-session=forged',
                                                            'Authorization': ''},
                        {'Cookie': cookie, 'Authorization': ''}):
            checked(bot.request(method, path, headers=headers,
                                **({'json': payload()} if method == 'POST' else {})), 401)
        for token in ('', ' ', 'smoke-token'):
            with patch.dict(os.environ, {'EPINEWS_TELEGRAM_FEEDBACK_TOKEN': token}):
                checked(bot.request(method, path, **({'json': payload()} if method == 'POST' else {})), 503)
    for method, path in [('GET', '/api/stories'),
                         ('GET', route(state).replace('/telegram/', '/ghost/')),
                         ('POST', route(state).replace('/telegram/', '/ghost/'))]:
        checked(bot.request(method, path, **({'json': {'label': 'like'}} if method == 'POST' else {})), 401)


def verify(owner, bot, state):
    fixtures(owner, state)
    auth(owner, bot, state)
    users = native(owner, state, 'GET', '/ghost/api/admin/users/?limit=all')['users']
    owner_id = next(u['id'] for u in users if u['email'] == 'owner@example.test')
    # Exercise the same integration browse used by the routes, without modifying responses.
    with httpx.Client(timeout=30) as client:
        raw = publication.request(client, 'GET', '', params={
            'filter': 'type:post+status:draft', 'limit': 'all',
            'order': 'updated_at desc', 'formats': 'html'})
    assert any(p['id'] == state['fixtures']['managed']['id'] for p in raw)
    assert all('type' not in p for p in raw), 'Expected pinned native Ghost missing-type serialization'

    def unchanged(action):
        before = snapshots(owner, state)
        result = action()
        assert snapshots(owner, state) == before, 'Vote operation mutated full native Ghost JSON'
        return result

    assessment_before = sql_snapshot(state)['newsletter_assessments']
    like_payload = payload()
    first = unchanged(lambda: vote(bot, state, like_payload))
    assert not first['replayed']
    assert first['feedback'] == {'label': 'like', 'event_id': first['event_id']}
    assert native(owner, state, 'GET', bridge(state)) == first['feedback']
    selected = examples(state)
    assert any(e['event_id'] == first['event_id'] and e['label'] == 'like' for e in selected)
    ignored = unchanged(lambda: native(owner, state, 'POST', bridge(state), json={'label': 'ignore'}))
    assert checked(bot.get(route(state)))['feedback'] == ignored
    clear_payload = payload('clear')
    cleared = unchanged(lambda: vote(bot, state, clear_payload))
    assert cleared['feedback'] == {'label': None, 'event_id': cleared['event_id']}
    assert native(owner, state, 'GET', bridge(state)) == cleared['feedback']
    assert examples(state) == []

    with connect() as db:
        for body, result in ((like_payload, first), (clear_payload, cleared)):
            event = db.execute('SELECT * FROM newsletter_feedback_events WHERE id=%s',
                               (result['event_id'],)).fetchone()
            assert event['story_id'] == state['fixtures']['managed']['story_id']
            assert event['semantics_version'] == SEMANTICS_VERSION and event['ghost_staff_id'] is None
            assert (event['telegram_user_id'], event['telegram_chat_id'], event['telegram_message_id'],
                    event['telegram_callback_id'], event['telegram_ghost_post_id']) == (
                        body['telegram_user_id'], CHAT, body['message_id'], body['callback_id'],
                        state['fixtures']['managed']['id'])
            assert event['label'] == body['label']
        staff = db.execute('SELECT * FROM newsletter_feedback_events WHERE id=%s',
                           (ignored['event_id'],)).fetchone()
        assert staff['ghost_staff_id'] == owner_id and staff['semantics_version'] == SEMANTICS_VERSION
        assert all(staff[key] is None for key in ('telegram_user_id', 'telegram_chat_id',
                   'telegram_message_id', 'telegram_callback_id', 'telegram_ghost_post_id'))

    # Prepare a real published post after voting; replay must bypass fresh Ghost eligibility.
    published_payload = payload()
    published_vote = unchanged(lambda: vote(bot, state, published_payload, 'published'))
    transition(owner, state, 'published', 'published')
    transition(owner, state, 'managed', 'published')
    before = snapshots(owner, state)
    events_before = sql_snapshot(state)['newsletter_feedback_events']
    with patch.object(httpx.HTTPTransport, 'handle_request', side_effect=AssertionError('Replay attempted Ghost HTTP')) as no_http:
        replay = vote(bot, state, like_payload)
        assert replay == {'feedback': cleared['feedback'], 'event_id': first['event_id'], 'replayed': True}
        assert vote(bot, state, published_payload, 'published') == {**published_vote, 'replayed': True}
        for changes in ({'label': 'ignore'}, {'telegram_user_id': 999},
                        {'telegram_chat_id': -9}, {'message_id': 999}):
            checked(bot.post(route(state), json={**like_payload, **changes}), 409)
        checked(bot.post(route(state, 'unmanaged'), json=like_payload), 409)
        assert no_http.call_count == 0
    assert snapshots(owner, state) == before
    assert sql_snapshot(state)['newsletter_feedback_events'] == events_before
    transition(owner, state, 'managed', 'draft')

    before = snapshots(owner, state)
    events_before = sql_snapshot(state)['newsletter_feedback_events']
    listed = checked(bot.get('/api/telegram/drafts?limit=20'))['drafts']
    listed_ids = {row['ghost_post_id'] for row in listed}
    assert state['fixtures']['managed']['id'] in listed_ids
    for name, code in [('unmanaged', 404), ('page', 404), ('published', 409), ('scheduled', 409)]:
        assert state['fixtures'][name]['id'] not in listed_ids
        checked(bot.get(route(state, name)), code)
        checked(bot.post(route(state, name), json=payload()), code)
    # Compare all rows, not just fixture membership: every listed identity is a real managed draft post.
    native_by_id = {p['id']: p for p in raw}
    with connect() as db:
        for row in listed:
            mapping = db.execute('SELECT story_id FROM newsletter_publications WHERE ghost_id=%s',
                                 (row['ghost_post_id'],)).fetchone()
            assert mapping and mapping['story_id'] == row['story_id']
            assert native_by_id[row['ghost_post_id']]['status'] == 'draft'
    single = checked(bot.get(route(state)))
    live = before['managed']['posts'][0]
    assert single['title'] == live['title'] and single['html'] == live['html']
    assert single['feedback'] == cleared['feedback']
    assert snapshots(owner, state) == before
    assert sql_snapshot(state)['newsletter_feedback_events'] == events_before
    assert sql_snapshot(state)['newsletter_assessments'] == assessment_before, 'Votes auto-created/changed assessment'
    state['replays'] = [
        {'name': 'managed', 'payload': like_payload, 'event_id': first['event_id']},
        {'name': 'published', 'payload': published_payload, 'event_id': published_vote['event_id']}]
    save(state)
    print('PASS: native missing-type browse, auth isolation, shared votes/clear, SQL provenance, '
          'preference examples, no automatic assessment, full Ghost JSON unchanged, '
          'published replay without HTTP, callback conflicts and live eligibility')


def persistence(owner, bot, state, mode):
    assert state.get('replays'), 'Run verify before persistence modes'
    posts = snapshots(owner, state)
    assert posts['published']['posts'][0]['status'] == 'published'
    assert posts['scheduled']['posts'][0]['status'] == 'scheduled'
    sql = sql_snapshot(state)
    with connect() as db:
        feedback = {name: current_feedback(db, value['story_id'])
                    for name, value in state['fixtures'].items() if 'story_id' in value}
    persistent_posts = json.loads(json.dumps(posts))
    # Native login updates related author clocks, not the posts themselves.
    for wrapper in persistent_posts.values():
        for values in wrapper.values():
            for value in values:
                for author in [*value['authors'], value['primary_author']]:
                    author.pop('last_seen', None)
                    author.pop('updated_at', None)
    current = {'events_sha256': digest(sql['newsletter_feedback_events']),
                'assessments_sha256': digest(sql['newsletter_assessments']),
                'feedback': feedback, 'posts': persistent_posts}
    for replay in state['replays']:
        with patch.object(httpx.HTTPTransport, 'handle_request', side_effect=AssertionError('Durable replay attempted HTTP')) as no_http:
            result = vote(bot, state, replay['payload'], replay['name'])
            assert result == {'feedback': feedback[replay['name']],
                              'event_id': replay['event_id'], 'replayed': True}
            assert no_http.call_count == 0
    assert native(owner, state, 'GET', bridge(state)) == feedback['managed']
    assert sql_snapshot(state) == sql
    assert snapshots(owner, state) == posts
    if mode == 'persistence-save':
        state['checkpoint'] = current
        save(state)
    else:
        assert current == state['checkpoint'], 'Feedback/events/assessments/native posts changed across recreation'
    print('PASS:', mode, 'scoped event hash, authoritative current state, original callback replay and full native posts')


def main():
    guard()
    os.umask(0o077)
    mode = sys.argv[1] if len(sys.argv) == 2 else 'verify'
    assert len(sys.argv) <= 2 and mode in ('verify', 'persistence-save', 'persistence-check')
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    with httpx.Client(base_url=BASE, headers={'Origin': ORIGIN}, timeout=30) as owner:
        native(owner, state, 'POST', '/ghost/api/admin/session/', 201,
               json={'username': 'owner@example.test', 'password': 'GhostSmoke-LocalOnly-20261012!'})
        key = integration_key(owner, state)
        with patch.dict(os.environ, {'EPINEWS_TELEGRAM_FEEDBACK_TOKEN': TOKEN,
            'EPINEWS_TELEGRAM_CHAT_ID': str(CHAT), 'GHOST_API_URL': 'http://ghost:2368',
            'GHOST_PUBLIC_URL': ORIGIN, 'GHOST_ADMIN_API_KEY': key,
            'EPINEWS_REQUIRE_AUTH': 'true'}):
            # No TestClient context/lifespan: do not initialize or activate unrelated work.
            bot = TestClient(app_module.app, headers={'Authorization': 'Bearer ' + TOKEN})
            try:
                # A real native session is not a Telegram credential; Telegram bearer cannot log into the bridge.
                checked(bot.get('/api/telegram/drafts', headers={'Authorization': '',
                            'Cookie': '; '.join(f'{k}={v}' for k, v in owner.cookies.items())}), 401)
                if mode == 'verify':
                    verify(owner, bot, state)
                else:
                    persistence(owner, bot, state, mode)
                with httpx.Client(base_url=BASE, headers={'Authorization': 'Bearer ' + TOKEN}) as anonymous:
                    native(anonymous, state, 'GET', bridge(state), 401)
            finally:
                bot.close()


if __name__ == '__main__':
    main()
