"""Real Ghost draft actions, ONLY retained epinews-smoke with worker held.

Mount backend at /app/newsletter and tests at /workspace/tests/newsletter;
PYTHONPATH=/app:/workspace/tests/newsletter. Modes: verify, persistence-save,
persistence-check (main operator recreates PostgreSQL/MySQL/Ghost between modes).
The native bridge requires the running backend's current code and cached smoke
Ghost integration key. No startup/lifespan, activation, or global queue draining.
All fixture/checkpoint writes use /home/epinews/draft-actions-smoke.json only.
"""

import json
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

import check_telegram_feedback_real as helper
from check_telegram_publish_real import editorial, no_put
from newsletter import draft_actions, publication
from newsletter.db import connect
from newsletter.feedback import current_feedback, write_feedback


STATE = Path('/home/epinews/draft-actions-smoke.json')
TITLE = 'SYNTHETIC draft actions verification — ليس خبراً حقيقياً'
ACTIONS = {'staff_like': 'like', 'staff_ignore': 'ignore', 'telegram_like': 'like',
           'telegram_ignore': 'ignore', 'bridge_like': 'like', 'bridge_ignore': 'ignore'}
KINDS = {**{name: 'posts' for name in ACTIONS}, 'survivor': 'posts',
         'unmanaged': 'posts', 'page': 'pages'}


def post(owner, state, name, *, absent=False):
    kind = KINDS[name]
    value = helper.native(owner, state, 'GET',
        f'/ghost/api/admin/{kind}/{state["fixtures"][name]["id"]}/?formats=lexical,html',
        404 if absent else 200)
    return None if absent else value[kind][0]


def snapshots(owner, state):
    return {name: post(owner, state, name, absent=name in state.get('results', {})
                       and ACTIONS[name] == 'ignore') for name in KINDS}


def fixtures(owner, state):
    for name, kind in KINDS.items():
        if name not in state.setdefault('fixtures', {}):
            value = helper.native(owner, state, 'POST', f'/ghost/api/admin/{kind}/?source=html', 201,
                json={kind: [{'title': TITLE, 'status': 'draft',
                             'html': '<p>SYNTHETIC initial saved draft.</p>',
                             'tags': [{'name': 'synthetic-draft-actions'}]}]})[kind][0]
            state['fixtures'][name] = {'id': value['id']}
            helper.save(state)
        fixture = state['fixtures'][name]
        value = post(owner, state, name)
        assert value['title'] == TITLE and value['status'] == 'draft', 'Never reset completed actions'
        with connect() as db:
            mapping = db.execute('SELECT story_id FROM newsletter_publications WHERE ghost_id=%s',
                                 (fixture['id'],)).fetchone()
            if name == 'unmanaged':
                assert mapping is None
                continue
            if mapping is None:
                assert 'story_id' not in fixture, 'Retained mapping lost; never silently recreate'
                story = helper.AssessmentSchemaTests.story(None, db)
                db.execute('UPDATE newsletter_stories SET headline=%s,body=%s WHERE id=%s',
                           (TITLE, 'SYNTHETIC immutable backend snapshot.', story['id']))
                db.execute("""UPDATE newsletter_jobs SET source_title=%s,source_url=%s,raw_content=%s
                    WHERE id=%s""", (TITLE, 'https://example.invalid/draft-actions',
                                     'SYNTHETIC saved evidence; no actual health news.', story['job_id']))
                db.execute("""INSERT INTO newsletter_publications
                    (story_id,integration_id,ghost_id,ghost_status,status,delivered_at)
                    VALUES (%s,%s,%s,'draft','published',now())""", (story['id'], uuid4(), fixture['id']))
                mapping = {'story_id': story['id']}
            assert fixture.get('story_id', mapping['story_id']) == mapping['story_id']
            fixture['story_id'] = mapping['story_id']
        helper.save(state)


def route(state, name, channel='ghost'):
    return f'/api/{channel}/posts/{state["fixtures"][name]["id"]}/feedback'


def staff_body(state, label):
    return {'label': label, 'ghost_staff_id': state['owner_id']}


def sql_snapshot(state):
    ids = [v['story_id'] for v in state['fixtures'].values() if 'story_id' in v]
    ghost_ids = [v['id'] for v in state['fixtures'].values()]
    with connect() as db:
        tables = {}
        for table, where, args, order in (
                ('newsletter_publications', 'story_id=ANY(%s)', ids, 'story_id'),
                ('newsletter_stories', 'id=ANY(%s)', ids, 'id'),
                ('newsletter_jobs', 'id IN (SELECT job_id FROM newsletter_stories WHERE id=ANY(%s))', ids, 'id'),
                ('newsletter_assessments', 'story_id=ANY(%s)', ids, 'id'),
                ('newsletter_feedback_events', 'story_id=ANY(%s)', ids, 'id'),
                ('newsletter_draft_actions', 'ghost_post_id=ANY(%s)', ghost_ids, 'ghost_post_id')):
            tables[table] = db.execute(f'SELECT to_jsonb(t) AS data FROM {table} t '
                                       f'WHERE {where} ORDER BY {order}', (args,)).fetchall()
        tables['current_feedback'] = {name: current_feedback(db, f['story_id'])
            for name, f in state['fixtures'].items() if 'story_id' in f}
    return tables


def no_recreation(state):
    # Challenge the real claim predicate with retryable deleted identities. Roll
    # back only these synthetic rows; use the actual process_publication SQL.
    for name, label in ACTIONS.items():
        if label != 'ignore':
            continue
        story_id = state['fixtures'][name]['story_id']
        with connect() as db, db.transaction(force_rollback=True):
            db.execute("""UPDATE newsletter_publications SET status='pending',available_at=now()
                WHERE story_id=%s""", (story_id,))
            with patch.object(publication, 'connect', return_value=nullcontext(db)), \
                    patch.dict(os.environ, {'GHOST_PUBLISHING_ENABLED': 'true'}), \
                    patch.object(publication, 'request', side_effect=AssertionError('Deleted identity attempted Ghost HTTP')):
                assert not publication.configuration_error()
                assert publication.process_publication(story_id=story_id) is False
            row = db.execute('SELECT status,claim_token FROM newsletter_publications WHERE story_id=%s',
                             (story_id,)).fetchone()
            assert row == {'status': 'pending', 'claim_token': None}, 'Deleted identity was claimed'


def replay(staff, bot, state):
    with no_put():
        for name, label in ACTIONS.items():
            expected = state['results'][name]
            # Bridge POSTs have their own native-session/edit permission checks;
            # after publish/delete those deliberately return 404. Durable replay
            # is checked on the underlying staff route with the real owner ID.
            if name.startswith('telegram_'):
                body = state['callbacks'][name]
                assert helper.checked(bot.post(route(state, name, 'telegram'), json=body)) == {
                    **expected, 'replayed': True}
                helper.checked(bot.post(route(state, name, 'telegram'),
                    json={**body, 'label': 'ignore' if label == 'like' else 'like'}), 409)
                helper.checked(bot.post(route(state, name, 'telegram'), json=helper.payload(label)), 409)
            else:
                assert helper.checked(staff.post(route(state, name), json=staff_body(state, label))) == expected
            helper.checked(staff.post(route(state, name),
                json=staff_body(state, 'ignore' if label == 'like' else 'like')), 409)
            helper.checked(staff.post(route(state, name), json=staff_body(state, 'clear')), 409)
            helper.checked(bot.post(route(state, name, 'telegram'),
                json=helper.payload('ignore' if label == 'like' else 'like')), 409)


def read_contract(staff, bot, state):
    survivor = helper.checked(bot.get(route(state, 'survivor', 'telegram')))
    assert survivor['action'] is None and survivor['feedback'] == {'label': None, 'event_id': None}
    assert helper.checked(staff.get(route(state, 'survivor'))) == {
        'label': None, 'event_id': None, 'action': None}
    listed = helper.checked(bot.get('/api/telegram/drafts?limit=20'))['drafts']
    item, = [p for p in listed if p['ghost_post_id'] == state['fixtures']['survivor']['id']]
    assert item == survivor
    for name, result in state['results'].items():
        assert helper.checked(staff.get(route(state, name))) == {
            'label': ACTIONS[name], 'event_id': result['event_id'], 'action': result['action']}


def page_reconciliation(owner, staff, state, *, create=False):
    # Synthetic accepted intent models a draft converted to a Page after intent
    # commit. A Page's existence must prevent absence-based delete acknowledgement.
    fixture = state['fixtures']['page']
    before = post(owner, state, 'page')
    assert before['status'] == 'draft' and before['title'] == TITLE
    if create:
        with connect() as db, db.transaction():
            event = write_feedback(db, fixture['story_id'], 'ignore', ghost_staff_id=state['owner_id'])
            draft_actions.persist_intent(db, fixture['id'], event['event_id'], 'delete')
        state['page_event_id'] = event['event_id']
        helper.save(state)
    expected = {'label': 'ignore', 'event_id': state['page_event_id'],
                'action': {'ghost_post_id': fixture['id'], 'status': 'uncertain'}}
    sql = sql_snapshot(state)
    with no_put():
        values = draft_actions.read_posts(ghost_post_id=fixture['id'], all_states=True)
        assert len(values) == 1 and values[0]['id'] == fixture['id'], 'Native Pages resource was not checked'
        assert helper.checked(staff.get(route(state, 'page'))) == expected
        assert helper.checked(staff.post(route(state, 'page'), json=staff_body(state, 'ignore'))) == expected
        helper.checked(staff.post(route(state, 'page'), json=staff_body(state, 'like')), 409)
    assert post(owner, state, 'page') == before, 'Reconciliation changed/deleted the Page'
    assert sql_snapshot(state) == sql, 'Page reconciliation changed its uncertain intent/history/mapping'


def verify(owner, staff, bot, state):
    assert not state.get('verified') and not state.get('results'), \
        'Existing actions retained: use persistence modes; never reset fixtures/barriers'
    with connect() as db:
        assert db.execute("SELECT to_regclass('newsletter_draft_actions') AS t").fetchone()['t'], \
            'Main must migrate/start the current smoke backend first'
    fixtures(owner, state)
    # Real Ghost edit after delivery: publication must use this saved version,
    # not the deliberately different immutable backend snapshot.
    for name in ACTIONS:
        value = post(owner, state, name)
        kind = KINDS[name]
        helper.native(owner, state, 'PUT', f'/ghost/api/admin/{kind}/{value["id"]}/?source=html',
            json={kind: [{'updated_at': value['updated_at'], 'title': TITLE,
                         'html': '<p>SYNTHETIC human-edited Arabic: نص محرر محفوظ.</p><p>Second edited paragraph.</p>',
                         'custom_excerpt': 'SYNTHETIC editor excerpt',
                         'tags': [{'name': 'synthetic-human-edited'}]}]})
        # Preserve an actual prior feedback event as well as the final decision.
        cleared = helper.checked(staff.post(route(state, name), json=staff_body(state, 'clear')))
        assert cleared['label'] is None and cleared['action'] is None
    before = snapshots(owner, state)
    sql_before = sql_snapshot(state)
    state['callbacks'] = {n: helper.payload(label) for n, label in ACTIONS.items() if n.startswith('telegram_')}
    helper.save(state)
    # Exercise the exact all_states filter against native Ghost, not a mock.
    for name in ACTIONS:
        values = draft_actions.read_posts(ghost_post_id=state['fixtures'][name]['id'], all_states=True)
        assert len(values) == 1 and values[0]['id'] == state['fixtures'][name]['id']
        assert values[0]['status'] == 'draft'

    for name, label in ACTIONS.items():
        if name.startswith('bridge_'):
            result = helper.native(owner, state, 'POST',
                f'/ghost/epinews-feedback/{state["fixtures"][name]["id"]}/', json={'label': label})
        elif name.startswith('telegram_'):
            result = helper.checked(bot.post(route(state, name, 'telegram'), json=state['callbacks'][name]))
            assert result['replayed'] is False
            assert result['feedback'] == {'label': label, 'event_id': result['event_id']}
        else:
            result = helper.checked(staff.post(route(state, name), json=staff_body(state, label)))
        assert result['action']['ghost_post_id'] == state['fixtures'][name]['id']
        assert result['action']['status'] == ('published' if label == 'like' else 'deleted')
        state.setdefault('results', {})[name] = result
        helper.save(state)
    after = snapshots(owner, state)
    for name, label in ACTIONS.items():
        if label == 'like':
            assert after[name]['status'] == 'published'
            assert before[name]['lexical'] and before[name]['html'] and before[name]['authors']
            assert editorial(after[name]) == editorial(before[name]), 'Like changed saved editorial fields'
        else:
            assert after[name] is None
            assert draft_actions.read_posts(ghost_post_id=state['fixtures'][name]['id'], all_states=True) == []
        helper.native(owner, state, 'GET', f'/ghost/epinews-feedback/{state["fixtures"][name]["id"]}/', 404)
    for name in ('survivor', 'unmanaged', 'page'):
        assert after[name] == before[name]
    sql = sql_snapshot(state)
    for table in ('newsletter_publications', 'newsletter_stories', 'newsletter_jobs', 'newsletter_assessments'):
        assert sql[table] == sql_before[table], ('Action changed immutable mapping/snapshot', table)
    history = sql['newsletter_feedback_events']
    assert history[:len(sql_before['newsletter_feedback_events'])] == sql_before['newsletter_feedback_events']
    assert len(history) == len(sql_before['newsletter_feedback_events']) + len(ACTIONS)
    assert len(sql['newsletter_draft_actions']) == len(ACTIONS)
    for name, label in ACTIONS.items():
        result = state['results'][name]
        event, = [r['data'] for r in history if r['data']['id'] == result['event_id']]
        action, = [r['data'] for r in sql['newsletter_draft_actions']
                   if r['data']['ghost_post_id'] == state['fixtures'][name]['id']]
        assert event['story_id'] == state['fixtures'][name]['story_id'] and event['label'] == label
        assert action['event_id'] == event['id'] and action['result'] == result['action']
        assert action['action'] == ('publish' if label == 'like' else 'delete')
        assert sql['current_feedback'][name] == {'label': label, 'event_id': event['id']}
        if name.startswith('telegram_'):
            body = state['callbacks'][name]
            assert event['ghost_staff_id'] is None
            assert (event['telegram_user_id'], event['telegram_chat_id'], event['telegram_message_id'],
                    event['telegram_callback_id'], event['telegram_ghost_post_id']) == (
                        body['telegram_user_id'], body['telegram_chat_id'], body['message_id'],
                        body['callback_id'], state['fixtures'][name]['id'])
        else:
            assert event['ghost_staff_id'] == state['owner_id'] and event['telegram_callback_id'] is None
    replay(staff, bot, state)
    no_recreation(state)
    with no_put():
        for name in ('unmanaged', 'page'):
            for label in ('like', 'ignore'):
                helper.checked(staff.post(route(state, name), json=staff_body(state, label)), 404)
                helper.checked(bot.post(route(state, name, 'telegram'), json=helper.payload(label)), 404)
    assert sql_snapshot(state) == sql, 'Replay/refusal/retry changed durable state'
    assert snapshots(owner, state) == after
    read_contract(staff, bot, state)
    page_reconciliation(owner, staff, state, create=True)
    state['verified'] = True
    helper.save(state)
    print('PASS: real staff/Telegram and native bridge publish/delete; edited content preserved; '
          'deletion absent; retained history/mapping; replay/conflict; scoped retry cannot recreate; '
          'GET action contract; Page reconciliation remains uncertain without mutation')


def persistence(owner, staff, bot, state, mode):
    assert state.get('verified'), 'Run verify first'
    posts = snapshots(owner, state)
    for name, label in ACTIONS.items():
        if label == 'ignore':
            assert posts[name] is None
            assert draft_actions.read_posts(ghost_post_id=state['fixtures'][name]['id'], all_states=True) == []
        else:
            assert posts[name]['status'] == 'published'
    assert all(posts[n]['status'] == 'draft' for n in ('survivor', 'unmanaged', 'page'))
    sql = sql_snapshot(state)
    replay(staff, bot, state)
    no_recreation(state)
    read_contract(staff, bot, state)
    page_reconciliation(owner, staff, state)
    assert sql_snapshot(state) == sql
    assert snapshots(owner, state) == posts
    # Native owner login advances related author clocks, not editorial content.
    for value in posts.values():
        if value is not None:
            for author in [*value['authors'], value['primary_author']]:
                author.pop('last_seen', None)
                author.pop('updated_at', None)
            # Ghost startup refreshes the default paid tier clock, not article content.
            for tier in value.get('tiers', []):
                tier.pop('updated_at', None)
    current = {'posts': posts, 'sql': sql}
    if mode == 'persistence-save':
        state['checkpoint'] = current
        helper.save(state)
    else:
        assert 'checkpoint' in state, 'Run persistence-save before recreation'
        assert current == state['checkpoint'], 'Native posts/deletion/history/mapping/actions changed across recreation'
    print('PASS:', mode, 'full posts, absent deletions, feedback/history/mapping/actions and replay/no-recreation')


def main():
    helper.guard()
    os.umask(0o077)
    mode = sys.argv[1] if len(sys.argv) == 2 else 'verify'
    assert len(sys.argv) <= 2 and mode in ('verify', 'persistence-save', 'persistence-check')
    assert helper.KEY_FILE.exists(), 'Reuse the existing dedicated smoke integration cache'
    originals = {p: p.read_bytes() if p.exists() else None for p in
                 (helper.STATE, Path('/home/epinews/telegram-publish-smoke.json'), helper.KEY_FILE)}
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    try:
        with patch.object(helper, 'STATE', STATE), httpx.Client(
                base_url=helper.BASE, headers={'Origin': helper.ORIGIN}, timeout=180) as owner:
            helper.native(owner, state, 'POST', '/ghost/api/admin/session/', 201,
                json={'username': 'owner@example.test', 'password': 'GhostSmoke-LocalOnly-20261012!'})
            users = helper.native(owner, state, 'GET', '/ghost/api/admin/users/?limit=all')['users']
            owner_id = next(u['id'] for u in users if u['email'] == 'owner@example.test')
            assert state.get('owner_id', owner_id) == owner_id
            state['owner_id'] = owner_id
            key = helper.integration_key(owner, state)
            with patch.dict(os.environ, {'EPINEWS_TELEGRAM_FEEDBACK_TOKEN': helper.TOKEN,
                    'EPINEWS_TELEGRAM_CHAT_ID': str(helper.CHAT), 'GHOST_API_URL': 'http://ghost:2368',
                    'GHOST_PUBLIC_URL': helper.ORIGIN, 'GHOST_ADMIN_API_KEY': key, 'EPINEWS_REQUIRE_AUTH': 'true'}):
                # No lifespan: main owns schema/startup and service recreation.
                staff = TestClient(helper.app_module.app,
                    headers={'Authorization': 'Bearer ' + os.environ['APP_TOKEN']})
                bot = TestClient(helper.app_module.app,
                    headers={'Authorization': 'Bearer ' + helper.TOKEN})
                try:
                    if mode == 'verify':
                        verify(owner, staff, bot, state)
                    else:
                        persistence(owner, staff, bot, state, mode)
                finally:
                    staff.close()
                    bot.close()
            print('BROWSER_FIXTURES', json.dumps({name: {'ghost_id': state['fixtures'][name]['id'],
                'editor': f'/ghost/#/editor/{KINDS[name][:-1]}/{state["fixtures"][name]["id"]}'}
                for name in ('survivor', 'unmanaged', 'page')}, sort_keys=True))
    finally:
        for path, original in originals.items():
            assert (path.read_bytes() if path.exists() else None) == original, 'Existing helper state/cache changed'


if __name__ == '__main__':
    main()
